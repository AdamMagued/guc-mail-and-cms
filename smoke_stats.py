"""Check anonymous aggregate counts with synthetic OAuth users, no GUC requests."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from cryptography.fernet import Fernet

from hosted_mail import Accounts, make_app
from smoke_hosted import ORIGIN, CALLBACK, sign_in


async def main():
    with TemporaryDirectory() as directory:
        database = Path(directory) / 'stats.sqlite'
        store = Accounts(database, Fernet.generate_key(), ORIGIN, (), allow_loopback_callbacks=True)
        app = make_app(store, verifier=lambda _auth: None)
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
        ) as client:
            assert store.public_stats() == dict(connectedAccounts=0, activeConnections=0, coverageComplete=True)
            _, one = await sign_in(client, 'student.one', 'synthetic-password')
            _, duplicate = await sign_in(client, 'STUDENT.ONE@student.guc.edu.eg', 'synthetic-password')
            await sign_in(client, 'student.two', 'synthetic-password')
            reply = await client.get('/public/stats')
            assert reply.status_code == 200 and reply.headers['cache-control'] == 'public, max-age=300'
            assert reply.json() == dict(connectedAccounts=2, activeConnections=3, coverageComplete=True)
            assert 'student' not in reply.text and 'password' not in reply.text
            with store.connection() as db:
                fingerprints = db.execute("SELECT data FROM oauth WHERE kind='account'").fetchall()
                assert len(fingerprints) == 3 and all(len(row[0]) == 64 for row in fingerprints)
            await store.revoke_token(await store.load_access_token(one['access_token']))
            assert store.public_stats()['connectedAccounts'] == 2
            await store.revoke_token(await store.load_access_token(duplicate['access_token']))
            assert store.public_stats()['connectedAccounts'] == 1
            # Older grants cannot be presented as a complete unique-account total.
            with store.transaction() as db:
                db.execute("DELETE FROM oauth WHERE kind='account'")
            assert store.public_stats() == dict(connectedAccounts=0, activeConnections=1, coverageComplete=False)
            with store.transaction() as db:
                db.execute("UPDATE oauth SET expires=0 WHERE kind='mailbox'")
            assert store.public_stats()['activeConnections'] == 0
        cms = Accounts(database, Fernet.generate_key(), ORIGIN, (), allow_loopback_callbacks=True, service='cms')
        app = make_app(cms, verifier=lambda _auth: None)
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
        ) as client:
            await sign_in(client, 'student.cms', 'synthetic-password', scope='cms')
            assert cms.public_stats()['connectedAccounts'] == 1
            assert store.public_stats()['connectedAccounts'] == 0
    print('PASS: unique accounts, provider deduplication, revocation, expiry, legacy coverage, service isolation and anonymous statistics.')


if __name__ == '__main__':
    asyncio.run(main())
