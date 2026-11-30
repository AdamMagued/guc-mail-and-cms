"""Verify public aliases with OAuth and SDK tool discovery; never send AI chats."""
import asyncio
import logging
import os
import re
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import smoke_hosted
from guc_mail import credentials

async def main():
    if os.environ.get('GUC_RUN_LIVE_TESTS') != '1':
        raise SystemExit('Set GUC_RUN_LIVE_TESTS=1 and explicit HTTPS GUC_MAIL_TEST_ISSUER / GUC_CMS_TEST_ISSUER to allow real sign-in.')
    for service in ('mail', 'cms'):
        issuer = os.environ['GUC_' + service.upper() + '_TEST_ISSUER'].rstrip('/')
        endpoint = os.environ['GUC_' + service.upper() + '_TEST_ENDPOINT']
        from urllib.parse import urlsplit
        for value in (issuer, endpoint):
            parsed = urlsplit(value)
            if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.query or parsed.fragment:
                raise SystemExit('Use explicit trusted HTTPS deployment URLs.')
        smoke_hosted.ORIGIN = issuer
        async with httpx.AsyncClient(timeout=120, follow_redirects=True) as public:
            challenge = await public.post(endpoint, json={}, headers=smoke_hosted.MCP_HEADERS)
            assert challenge.status_code == 401, (service, challenge.status_code)
            metadata_url = re.search(r'resource_metadata="([^"]+)"', challenge.headers['www-authenticate'])[1]
            metadata = (await public.get(metadata_url)).json()
            assert metadata['resource'] == endpoint
            assert metadata['authorization_servers'] == [issuer + '/']
            assert challenge.headers['cache-control'] == 'no-store'
        async with httpx.AsyncClient(base_url=issuer, timeout=120) as client:
            client_id, tokens = await smoke_hosted.sign_in(client, *credentials(), scope=service, resource=endpoint)
            try:
                async with httpx.AsyncClient(headers={'Authorization':'Bearer '+tokens['access_token']}, timeout=120) as transport:
                    for target in (endpoint, issuer + '/mcp'):
                        async with streamable_http_client(target, http_client=transport) as (read, write, _), ClientSession(read, write) as session:
                            await session.initialize()
                            names = {t.name for t in (await session.list_tools()).tools}
                            assert names == ({'search','fetch','create_draft'} if service=='mail' else {'list_courses','search','fetch'})
            finally:
                revoked = await client.post('/revoke', data={'client_id':client_id,'client_secret':'','token':tokens['refresh_token']})
                assert revoked.status_code == 200
            print('PASS:', service, 'short URL discovery, GUC sign-in, OAuth, SDK tools, original endpoint compatibility, revocation')

if __name__ == '__main__':
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(main())
