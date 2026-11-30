"""Read a PDF on stdin in a disposable, resource-bounded Unix process."""
import io
import json
import sys


def main():
    import resource
    # Fail closed if the host cannot enforce parsing limits.
    resource.setrlimit(resource.RLIMIT_AS, (384 * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    # The parent supplies its trusted installed dependency directory, never PDF data.
    if len(sys.argv) == 2:
        sys.path.insert(0, sys.argv[1])
    from pypdf import PdfReader
    data = sys.stdin.buffer.read(12 * 1024 * 1024 + 1)
    if len(data) > 12 * 1024 * 1024:
        raise ValueError('PDF exceeds input limit')
    pdf = PdfReader(io.BytesIO(data))
    chunks, length = [], 0
    for page in pdf.pages[:80]:
        chunk = page.extract_text() or ''
        chunks.append(chunk[:100_000 - length])
        length += len(chunk)
        if length >= 100_000:
            break
    body = '\n\n'.join(chunks)
    print(json.dumps({'text': body[:100_000], 'truncated': len(pdf.pages) > len(chunks) or len(body) > 100_000 or length > 100_000}))


if __name__ == '__main__':
    main()
