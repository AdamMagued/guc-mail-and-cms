"""Synthetic CMS archive reads and original-file delivery through the public tool interface."""
import asyncio
import io
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import httpx
from cryptography.fernet import Fernet

import guc_cms
from hosted_mail import Accounts, make_app
from smoke_cms import COURSES, PAGE
from smoke_documents import pdf
from smoke_hosted import MCP_HEADERS, ORIGIN, sign_in


def fixture():
    out = io.BytesIO()
    with ZipFile(out, 'w', ZIP_DEFLATED) as archive:
        archive.writestr('lab/main.cpp', 'int main() {}')
        archive.writestr('notes.pdf', pdf())
        archive.writestr('nested.zip', b'opaque')
        archive.writestr('../outside.txt', 'outside')
        link = ZipInfo('external.txt')
        link.external_attr = 0o120777 << 16
        archive.writestr(link, '/outside')
        archive.writestr('binary.txt', b'\x00data')
        archive.writestr('large.txt', b'x' * (4 * 1024 * 1024 + 1))
    return out.getvalue()


async def main():
    course = guc_cms.parse_courses(COURSES)[0]
    archive = fixture()
    name = 'lab.zip'
    data = archive
    def read(_client, url, limit=None):
        if '/Uploads/' not in url:
            return PAGE.replace('notes.pdf', name).encode(), 'text/html'
        if len(data) > limit:
            raise ValueError('CMS resource exceeds limit')
        return data, 'application/octet-stream'

    with TemporaryDirectory() as directory:
        accounts = Accounts(Path(directory)/'oauth.sqlite', Fernet.generate_key(), ORIGIN, (), True, service='guc')
        app = make_app(accounts, verifier=lambda _auth: None)
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            client_id, tokens = await sign_in(client, 'synthetic', 'secret', scope='guc')
            headers = {**MCP_HEADERS, 'Authorization': 'Bearer ' + tokens['access_token']}
            async def call(tool, **args):
                r = await client.post('/mcp', headers=headers, json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':tool, 'arguments':{'id':'c12-s3-m4', **args}}})
                r.raise_for_status()
                return r.json()['result']
            with patch('guc_cms.courses_for', return_value=[course]), patch('guc_cms.read', side_effect=read):
                listing = (await call('read_cms', page_count=2))['structuredContent']
                assert [m['name'] for m in listing['archive_members']] == ['lab/main.cpp', 'notes.pdf']
                assert listing['next_page'] == 3
                rest = (await call('read_cms', page_start=3))['structuredContent']
                assert [m['name'] for m in rest['archive_members']] == ['nested.zip', 'binary.txt', 'large.txt']
                assert not rest['archive_members'][0]['readable'] and not rest['archive_members'][2]['readable']
                assert 'int main()' in (await call('read_cms', member_index=0))['structuredContent']['document_text']
                assert 'SECOND' in (await call('read_cms', member_index=1, page_start=2))['structuredContent']['document_text']
                for index in (2, 3, 4, 100):
                    assert (await call('read_cms', member_index=index)).get('isError')
                assert (await call('download_file', file_index=1)).get('isError')
                assert (await call('download_file', id='c999-s3-m4')).get('isError')
                for name, data, mime in [('lab.zip', archive, 'application/zip'), ('lab.csv', b'a,b', 'text/csv'), ('lab.unknown', b'original', 'application/octet-stream')]:
                    url = (await call('download_file'))['structuredContent']['download_url']
                    download = await client.get(url)
                    assert download.content == data and download.headers['content-type'].split(';')[0] == mime
                    assert f'filename="{name}"' in download.headers['content-disposition']
                    assert download.headers['cache-control'] == 'no-store' and download.headers['x-content-type-options'] == 'nosniff'
                data = b'Z' * (4 * 1024 * 1024)
                assert (await client.get(url)).content == data
                data += b'Z'
                assert (await client.get(url)).status_code == 410
                with patch('guc_cms.courses_for', return_value=[]):
                    assert (await client.get(url)).status_code == 410
                name, data = 'changed.zip', archive
                assert (await client.get(url)).status_code == 410
                await client.post('/revoke', data={'client_id':client_id,'client_secret':'','token':tokens['refresh_token']})
                assert (await client.get(url)).status_code == 404
    print('PASS: archive listing, member reads, original downloads, limits, file identity, and revocation.')


if __name__ == '__main__':
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
