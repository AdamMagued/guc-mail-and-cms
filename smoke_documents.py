"""Regression checks for paginated course files, visual pages and private downloads."""
import asyncio
import base64
import hashlib
import re
import io
import json
import logging
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import httpx
from cryptography.fernet import Fernet
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

import guc_cms
from hosted_mail import Accounts, make_app
from smoke_cms import COURSES, PAGE
from smoke_hosted import ORIGIN, MCP_HEADERS, sign_in


def pdf():
    writer = PdfWriter()
    for label in ('FIRST', 'SECOND', 'THIRD'):
        page = writer.add_blank_page(width=600, height=400)
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(('0 0 1 rg 100 100 150 150 re f BT /F1 24 Tf 40 300 Td (' + label + ') Tj ET').encode())
        page[NameObject('/Contents')] = writer._add_object(stream)
    output = io.BytesIO(); writer.write(output)
    return output.getvalue()


def pptx():
    output = io.BytesIO()
    with ZipFile(output, 'w') as archive:
        archive.writestr('ppt/presentation.xml', '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><p:sldIdLst><p:sldId id="256" r:id="second"/><p:sldId id="257" r:id="first"/></p:sldIdLst></p:presentation>')
        archive.writestr('ppt/_rels/presentation.xml.rels', '<Relationships><Relationship Id="first" Target="slides/slide1.xml"/><Relationship Id="second" Target="slides/slide2.xml"/></Relationships>')
        archive.writestr('ppt/slides/slide1.xml', '<slide><t>LAST SLIDE</t></slide>')
        archive.writestr('ppt/slides/slide2.xml', '<slide><t>' + 'x'*15000 + '</t></slide>')
    return output.getvalue()


def documents():
    course = guc_cms.parse_courses(COURSES)[0]
    entries = [{'id': str(i), 'title': 'notes', 'text': 'notes', 'course': 'Test'} for i in range(19)]
    with patch('guc_cms.credentials', return_value=('synthetic', 'secret')), patch('guc_cms.courses_for', return_value=[course]), patch('guc_cms.course_records', return_value=entries):
        seen, offset = [], 0
        while True:
            page = guc_cms.search('', limit=4, offset=offset)
            seen += [x['id'] for x in page['results']]
            if not page['has_more']: break
            offset = page['next_offset']
        assert seen == [str(i) for i in range(19)]
    if sys.platform != 'linux':
        print('PASS: result pagination; file parser requires Linux (checked in CI/container).')
        return
    page = guc_cms.parse_document(pdf(), 'pdf', 2, 1)
    assert 'SECOND' in page['text'] and 'FIRST' not in page['text'] and page['next_page'] == 3
    image = guc_cms.parse_document(pdf(), 'images', 2, 1)
    assert image['total_pages'] == 3 and base64.b64decode(image['images'][0]['data']).startswith(b'\xff\xd8')
    offset, parts, start = 0, [], 1
    for _ in range(5):
        result = guc_cms.parse_document(pptx(), 'pptx', start, 1, offset)
        parts.append(result['text'])
        start, offset = result['next_page'], result['next_character_offset']
        if start is None: break
    assert ''.join(parts).count('x') == 15000 and 'LAST SLIDE' in parts[-1]
    print('PASS: PDF page ranges, PDF visual rendering, PPTX presentation order and lossless text continuation.')


async def native_pdf_delivery():
    original = pdf()
    endpoint = ORIGIN + '/guc'
    with TemporaryDirectory() as directory:
        accounts = Accounts(Path(directory) / 'oauth.sqlite', Fernet.generate_key(), ORIGIN, (), True,
                            service='guc', resource_alias=endpoint)
        app = make_app(accounts, verifier=lambda _auth: None)
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
        ) as client:
            _, token = await sign_in(client, 'synthetic', 'secret', scope='guc', resource=endpoint)
            call = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
                'name': 'download_file', 'arguments': {'id': 'c12-s3-m4', 'attach_pdf': True},
            }}
            with patch('guc_cms.resolve_file', return_value=({'title': 'Assignment'}, 'https://cms.guc.edu.eg/assignment.pdf')), \
                 patch('guc_cms.read', return_value=(original, 'application/pdf')):
                for provider in ('Google', 'Claude', 'ChatGPT'):
                    response = await client.post(endpoint, json=call, headers={
                        **MCP_HEADERS, 'Authorization': 'Bearer ' + token['access_token'], 'User-Agent': provider,
                    })
                    response.raise_for_status()
                    result = response.json()['result']
                    assert not result.get('isError')
                    text, embedded_pdf = result['content']
                    assert text['type'] == 'text' and 'canvas_html' not in text['text']
                    assert embedded_pdf['type'] == 'resource'
                    resource = embedded_pdf['resource']
                    assert resource['mimeType'] == 'application/pdf'
                    assert base64.b64decode(resource['blob'], validate=True) == original
                    if provider == 'Google':
                        assert resource['uri'].startswith(ORIGIN + '/download?')
                        preview = await client.get(resource['uri'])
                        assert preview.content == original
                        assert preview.headers['content-disposition'].startswith('inline;')
                    else:
                        assert resource['uri'] == 'guc://materials/c12-s3-m4/0.pdf'
    print('PASS: Gemini HTTPS PDF and Claude/ChatGPT resources return the original bytes.')


async def main():
    template = Path('connect.html').read_text()
    script = re.search(r'<script>(.*?)</script>', template, re.S)[1]
    from hosted_mail import BROWSER_HEADERS
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    assert "sha256-" + digest in BROWSER_HEADERS['Content-Security-Policy']
    assert "button.disabled = true" in script and "Connecting…" in script
    documents()
    course = guc_cms.parse_courses(COURSES)[0]
    oversized = False
    def fake_read(_client, url, **_kwargs):
        if oversized and url.endswith('.pdf'):
            raise guc_cms.ResourceTooLarge()
        if url.endswith('.pdf'): return pdf(), 'application/pdf'
        return PAGE.encode(), 'text/html'
    with TemporaryDirectory() as directory:
        accounts = Accounts(Path(directory)/'oauth.sqlite', Fernet.generate_key(), ORIGIN, (), True, service='cms')
        app = make_app(accounts, verifier=lambda _auth: None)
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            client_id, token = await sign_in(client, 'synthetic', 'secret', scope='cms')
            async def call(name, arguments):
                response = await client.post('/mcp', headers={**MCP_HEADERS, 'Authorization': 'Bearer '+token['access_token']}, json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':arguments}})
                assert response.status_code == 200
                return response.json()['result']
            with patch('guc_cms.courses_for', return_value=[course]), patch('guc_cms.read', side_effect=fake_read):
                result = await call('download_file', {'id':'c12-s3-m4', 'attach_pdf': False})
                assert not result.get('isError'), result
                url = result['structuredContent']['download_url']
                download = await client.get(url)
                assert download.status_code == 200 and download.content.startswith(b'%PDF')
                assert 'attachment;' in download.headers['content-disposition']
                assert download.headers['cache-control'] == 'no-store'
                assert (await client.get('/download?token=invalid')).status_code == 404
                oversized = True
                redirect = await client.get(url)
                assert redirect.status_code == 303 and redirect.headers['location'] == result['structuredContent']['original_cms_url']
                oversized = False
                denied = await call('download_file', {'id':'c999-s3-m4'})
                assert denied.get('isError')
                if sys.platform == 'linux':
                    result = await call('read_pages', {'id':'c12-s3-m4'})
                    assert not result.get('isError'), result
                    assert any(x['type']=='image' for x in result['content'])
                await client.post('/revoke', data={'client_id':client_id,'client_secret':'','token':token['refresh_token']})
                assert (await client.get(url)).status_code == 404
    print('PASS: authenticated file-link creation, original PDF downloads, course access checks and link revocation.')
    await native_pdf_delivery()


if __name__ == '__main__':
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
