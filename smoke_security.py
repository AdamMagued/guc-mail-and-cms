"""Synthetic regression checks for public OAuth abuse controls and PDF isolation."""
import asyncio
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from cryptography.fernet import Fernet
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from hosted_mail import Accounts, GRANT_LIFETIME, make_app
import smoke_hosted


async def main():
    with TemporaryDirectory() as directory:
        database = Path(directory) / 'test.sqlite'
        args = (database, Fernet.generate_key(), smoke_hosted.ORIGIN, ())
        mail = Accounts(*args, allow_loopback_callbacks=True)
        cms = Accounts(*args, allow_loopback_callbacks=True, service='cms')
        assert all(mail.allow_login('flow'+str(i), 'ip'+str(i), 'Student@GUC.EDU.EG') for i in range(10))
        assert not cms.allow_login('new-flow', 'new-ip', 'student')
        assert all(mail.allow_public_request('/register', 'test-ip') for _ in range(200))
        assert not mail.allow_public_request('/register', 'test-ip')
        app = make_app(mail, verifier=lambda auth: None)
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=smoke_hosted.ORIGIN) as client:
            assert (await client.post('/register', content=b'x'*16385)).status_code == 413
            assert (await client.get('/authorize?'+'x'*8193)).status_code == 414
            assert (await client.get('/maintenance/purge')).status_code == 404
            secret = secrets.token_urlsafe(32)
            with patch.dict(os.environ, {'CRON_SECRET':secret}):
                assert (await client.get('/maintenance/purge', headers={'Authorization':'Bearer wrong'})).status_code == 404
                assert (await client.get('/maintenance/purge', headers={'Authorization':'Bearer '+secret})).status_code == 200
            client_id, tokens = await smoke_hosted.sign_in(client, 'replay.user', 'synthetic-password')
            refresh = {'grant_type':'refresh_token','client_id':client_id,'refresh_token':tokens['refresh_token']}
            renewed = await client.post('/token', data=refresh)
            assert renewed.status_code == 200
            assert (await client.post('/token', data=refresh)).status_code == 400
            assert (await smoke_hosted.search_mail(client, renewed.json()['access_token'])).status_code == 401
            assert (await client.post('/token', data={**refresh, 'refresh_token':renewed.json()['refresh_token']})).status_code == 400
        with mail.transaction() as db:
            mail.put(db, 'mailbox', 'expired-test', 'synthetic-ciphertext', 1)
        mail.purge()
        with mail.connection() as db:
            assert db.execute("SELECT COUNT(*) FROM oauth WHERE expires<=?", (1,)).fetchone()[0] == 0
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    font = DictionaryObject({NameObject('/Type'):NameObject('/Font'), NameObject('/Subtype'):NameObject('/Type1'), NameObject('/BaseFont'):NameObject('/Helvetica')})
    page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):writer._add_object(font)})})
    stream = DecodedStreamObject(); stream.set_data(b'BT /F1 12 Tf 40 200 Td (Security test PDF) Tj ET')
    page[NameObject('/Contents')] = writer._add_object(stream)
    buffer=io.BytesIO();writer.write(buffer)
    command=[sys.executable,'-I','-B',str(Path(__file__).with_name('pdf_text.py'))]
    parsed=subprocess.run(command,input=buffer.getvalue(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=15,env={})
    if sys.platform == 'linux':
        assert parsed.returncode == 0 and 'Security test PDF' in json.loads(parsed.stdout)['text']
    else:
        assert parsed.returncode != 0  # Unsupported limits fail closed; live Linux check runs separately.
    assert subprocess.run(command,input=b'not a PDF',stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=15,env={}).returncode != 0
    print('PASS: OAuth request caps, cross-service account throttles, rate limits, authenticated cleanup, refresh-family replay revocation, bounded PDF parser.')


if __name__ == '__main__':
    import logging
    logging.getLogger('httpx').setLevel(logging.WARNING)
    asyncio.run(main())
