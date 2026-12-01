"""Parse untrusted course files in a disposable, resource-bounded Unix process."""
import io
import json
import sys
import re
import stat
import zipfile


TEXT_EXTENSIONS = {'txt', 'md', 'csv', 'tsv', 'json', 'xml', 'html', 'css', 'sql', 'py',
                   'js', 'ts', 'java', 'c', 'h', 'cpp', 'hpp', 'cs', 'v', 'vhd', 'asm'}


def zip_member(archive, start, count, index):
    entries = archive.infolist()
    if len(entries) > 4000 or sum(info.file_size for info in entries) > 64 * 1024 * 1024:
        raise ValueError('Archive exceeds extraction limits')
    members = []
    for info in entries:
        name = info.orig_filename
        parts = name.split('/')
        if (info.is_dir() or len(name) > 256 or not name.isprintable() or '\\' in name
                or ':' in name or any(part in ('', '.', '..') for part in parts)
                or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)):
            continue
        extension = parts[-1].rpartition('.')[2].lower() if '.' in parts[-1] else ''
        readable = (extension in TEXT_EXTENSIONS | {'pdf', 'docx', 'pptx'}
                    and info.file_size <= 4 * 1024 * 1024 and not info.flag_bits & 1
                    and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))
        members.append((info, extension, readable))
    if index is None:
        if start > max(1, len(members)):
            raise ValueError('Archive listing offset outside range')
        end = min(len(members), start - 1 + count)
        return {'archive_members': [
            {'member_index': i, 'name': info.filename, 'bytes': info.file_size, 'readable': readable}
            for i, (info, _, readable) in enumerate(members[start - 1:end], start - 1)
        ], 'total_members': len(members), 'next_page': end + 1 if end < len(members) else None}
    if not 0 <= index < len(members) or not members[index][2]:
        raise ValueError('Unavailable archive member')
    info, extension, _ = members[index]
    return info.filename, extension, archive.read(info)


def main():
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (384 * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (12, 12))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    if len(sys.argv) >= 2:
        sys.path.insert(0, sys.argv[1])
    mode = sys.argv[2] if len(sys.argv) > 2 else 'pdf'
    start = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 80
    character_offset = int(sys.argv[5]) if len(sys.argv) > 5 else 0
    if not 0 <= character_offset <= 1000000:
        raise ValueError('Invalid text offset')
    if not 1 <= start <= 10000 or not 1 <= count <= 80:
        raise ValueError('Invalid page range')
    data = sys.stdin.buffer.read(12 * 1024 * 1024 + 1)
    if len(data) > 12 * 1024 * 1024:
        raise ValueError('Document exceeds input limit')
    member = {}
    if mode == 'zip':
        index = int(sys.argv[6]) if len(sys.argv) > 6 else None
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            result = zip_member(archive, start, count, index)
        if isinstance(result, dict):
            print(json.dumps(result))
            return
        name, mode, data = result
        member = {'member_index': index, 'member_name': name}
    if mode == 'images':
        import base64
        import math
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(data)
        total = len(doc)
        if start > total or count > 3:
            raise ValueError('Invalid visual page range')
        images = []
        for i in range(start - 1, min(total, start - 1 + count)):
            page = doc[i]
            width, height = page.get_size()
            if not all(math.isfinite(x) and x > 0 for x in (width, height)):
                raise ValueError('Invalid PDF dimensions')
            bitmap = page.render(scale=min(2, 1440 / max(width, height)))
            image = bitmap.to_pil().convert('RGB')
            output = io.BytesIO()
            image.save(output, format='JPEG', quality=85)
            if output.tell() > 750000:
                image.thumbnail((1024, 1024))
                output = io.BytesIO()
                image.save(output, format='JPEG', quality=65)
            if output.tell() > 750000:
                raise ValueError('Rendered page exceeds response limit')
            images.append({'page': i + 1, 'data': base64.b64encode(output.getvalue()).decode()})
            image.close()
            bitmap.close()
            page.close()
        doc.close()
        end = start - 1 + len(images)
        print(json.dumps({'images': images, 'total_pages': total, 'page_start': start,
                          'next_page': end + 1 if end < total else None}))
        return
    if mode == 'pdf':
        from pypdf import PdfReader
        doc = PdfReader(io.BytesIO(data))
        total = len(doc.pages)
        pages = (doc.pages[i].extract_text() or '' for i in range(start - 1, min(total, start - 1 + count)))
    elif mode in TEXT_EXTENSIONS:
        text = data.decode('utf-8-sig')
        if any(ord(c) < 32 and c not in '\r\n\t\f' for c in text):
            raise ValueError('Archive member contains binary data')
        total = max(1, (len(text) + 7999) // 8000)
        pages = (text[i * 8000:(i + 1) * 8000] for i in range(start - 1, min(total, start - 1 + count)))
    elif mode in ('pptx', 'docx'):
        from defusedxml.ElementTree import fromstring
        archive = zipfile.ZipFile(io.BytesIO(data))
        entries = archive.infolist()
        if len(entries) > 4000 or sum(i.file_size for i in entries) > 64 * 1024 * 1024:
            raise ValueError('Office archive exceeds extraction limit')
        if mode == 'pptx':
            # Follow presentation order, not slide filenames (which can be reordered).
            relationships = fromstring(archive.read('ppt/_rels/presentation.xml.rels'))
            targets = {r.attrib['Id']: r.attrib.get('Target', '') for r in relationships}
            presentation = fromstring(archive.read('ppt/presentation.xml'))
            names = []
            for slide in presentation.iter('{http://schemas.openxmlformats.org/presentationml/2006/main}sldId'):
                rid = slide.attrib.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
                target = targets.get(rid, '')
                name = target.lstrip('/') if target.startswith('/') else 'ppt/' + target
                if not re.fullmatch(r'ppt/slides/slide\d+\.xml', name):
                    raise ValueError('Invalid slide target')
                names.append(name)
        else:
            names = ['word/document.xml']
        total = len(names)
        def office_text(name):
            if archive.getinfo(name).file_size > 4 * 1024 * 1024:
                raise ValueError('Office XML exceeds extraction limit')
            tree = fromstring(archive.read(name))
            return '\n'.join(n.text for n in tree.iter() if n.tag.rsplit('}', 1)[-1] == 't' and n.text)
        pages = (office_text(name) for name in names[start - 1:start - 1 + count])
    else:
        raise ValueError('Unsupported document type')
    if start > total:
        raise ValueError('Page is outside document')
    chunks, length = [], 0
    next_page, next_character_offset = None, 0
    for number, chunk in enumerate(pages, start):
        offset = character_offset if number == start else 0
        if offset > len(chunk):
            raise ValueError('Character offset is outside page')
        remaining = chunk[offset:]
        heading = f'Page {number}\n'
        available = 6000 - length - len(heading)
        if available < 1:
            next_page = number
            break
        part = remaining[:available]
        chunks.append(heading + part)
        length += len(chunks[-1])
        if len(part) < len(remaining):
            next_page = number
            next_character_offset = offset + len(part)
            break
    end = start - 1 + len(chunks)
    if next_page is None and end < total:
        next_page = end + 1
    print(json.dumps({**member, 'text': '\n\n'.join(chunks), 'total_pages': total,
                      'page_start': start, 'page_end': end,
                      'next_page': next_page, 'next_character_offset': next_character_offset,
                      'text_truncated': next_character_offset > 0,
                      'truncated': next_page is not None}))


if __name__ == '__main__':
    main()
