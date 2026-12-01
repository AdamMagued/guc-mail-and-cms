"""Verify deployed OAuth and real GUC search, then revoke the disposable connection.

No requests are sent to AI chat sites. Requires existing local GUC credentials.
"""
import asyncio
import logging
import os

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import smoke_hosted
from guc_mail import credentials


async def main():
    if os.environ.get('GUC_RUN_LIVE_TESTS') != '1':
        raise SystemExit('Set GUC_RUN_LIVE_TESTS=1 to allow real sign-in to your explicitly configured HTTPS deployment.')
    origin = os.environ['GUC_REMOTE_TEST_URL'].rstrip('/')
    from urllib.parse import urlsplit
    url = urlsplit(origin)
    if url.scheme != 'https' or not url.hostname or url.path or url.username or url.query or url.fragment:
        raise SystemExit('Use an explicit trusted HTTPS origin.')
    scope = os.environ.get('GUC_REMOTE_SERVICE', 'mail')
    smoke_hosted.ORIGIN = origin
    async with httpx.AsyncClient(base_url=origin, timeout=180) as client:
        metadata = (await client.get('/.well-known/oauth-authorization-server')).json()
        assert metadata['issuer'] == origin + '/'
        assert metadata['authorization_response_iss_parameter_supported']
        assert (await smoke_hosted.search_mail(client)).status_code == 401
        client_id, tokens = await smoke_hosted.sign_in(client, *credentials(), scope=scope)
        try:
            async with httpx.AsyncClient(
                headers={"Authorization": "Bearer " + tokens['access_token']}, timeout=180,
            ) as transport_client, streamable_http_client(
                origin + '/mcp', http_client=transport_client,
            ) as (read, write, _), ClientSession(read, write) as session:
                await session.initialize()
                tools = {tool.name for tool in (await session.list_tools()).tools}
                assert tools == ({'list_courses', 'search', 'fetch', 'read_pages', 'download_file'} if scope == 'cms' else {'search', 'fetch', 'create_draft'})
                arguments = {'query': '', 'limit': 1}
                if scope == 'cms':
                    courses = await session.call_tool('list_courses', {})
                    assert not courses.isError and courses.structuredContent['courses']
                    arguments.update(course_id=courses.structuredContent['courses'][0]['id'], limit=50)
                result = await session.call_tool('search', arguments)
                assert not result.isError, 'Deployed mail search failed'
                messages = result.structuredContent['results']
                assert messages, 'Mailbox search returned no messages'
                selected = next((r for r in messages if r.get('files') and r['files'][0].endswith('.pdf')), messages[0]) if scope == 'cms' else messages[0]
                fetched = await session.call_tool('fetch', {'id': selected['id']})
                assert not fetched.isError and fetched.structuredContent['id'] == selected['id']
                if scope == 'cms' and selected.get('files'):
                    assert fetched.structuredContent['document_text_available']
                if scope == 'cms':
                    visual = await session.call_tool('read_pages', {'id': selected['id'], 'page_start': 1})
                    assert not visual.isError and any(c.type == 'image' for c in visual.content), 'Live PDF visuals failed'
                    link = await session.call_tool('download_file', {'id': selected['id']})
                    assert not link.isError
                    download = await client.get(link.structuredContent['download_url'])
                    assert download.status_code == 200 and download.content.startswith(b'%PDF'), 'Live original PDF download failed'
                    print('PASS: production PDF page images and original PDF downloads.')
                    for course in courses.structuredContent['courses']:
                        batch = await session.call_tool('search', {'query': '', 'course_id': course['id'], 'limit': 50})
                        slides = next((r for r in batch.structuredContent['results'] if any(f.endswith('.pptx') for f in r.get('files', []))), None)
                        if slides:
                            index = next(i for i,f in enumerate(slides['files']) if f.endswith('.pptx'))
                            deck = await session.call_tool('fetch', {'id': slides['id'], 'file_index': index})
                            assert not deck.isError and deck.structuredContent['document_text'], 'Live PPTX reading failed'
                            print('PASS: production PowerPoint slide text from a real GUC course.')
                            break
                assert (await session.call_tool('search', {'query': '', 'limit': 0})).isError
                print(f'PASS: deployed {scope} OAuth, real GUC login, SDK discovery, search/read, validation, and Neon storage.')
        finally:
            revoked = await client.post('/revoke', data={
                'client_id': client_id, 'client_secret': '', 'token': tokens['refresh_token'],
            })
            assert revoked.status_code == 200
            assert (await smoke_hosted.search_mail(client, tokens['access_token'])).status_code == 401
            print('PASS: test connection revoked; stored test mailbox credential removed.')


if __name__ == '__main__':
    logging.getLogger('httpx').setLevel(logging.WARNING)
    asyncio.run(main())
