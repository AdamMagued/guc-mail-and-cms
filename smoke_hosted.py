"""Exercise browser sign-in and OAuth client isolation without contacting AI sites."""
import asyncio
import base64
import hashlib
import logging
import os
import secrets
from html import unescape
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager
from urllib.parse import urlencode, parse_qsl, urlunsplit
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import httpx
from cryptography.fernet import Fernet

from guc_mail import credentials
from hosted_mail import Accounts, make_app, verify_login

ORIGIN = "http://127.0.0.1:8432"
CALLBACK = "http://127.0.0.1:49321/callback"
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}


async def sign_in(client, user, password, scope="mail", callback=CALLBACK, resource=None, manage_mail=False):
    registered = await client.post("/register", json={
        "redirect_uris": [callback], "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
    })
    assert registered.status_code == 201, registered.text
    client_id = registered.json()["client_id"]
    verifier = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(32)
    authorized = await client.get("/authorize", params={
        "response_type": "code", "client_id": client_id, "redirect_uri": callback,
        "code_challenge": challenge, "code_challenge_method": "S256", "state": state,
        "resource": resource or ORIGIN + "/mcp", "scope": scope,
    })
    denied_scope = await client.get("/authorize", params={
        "response_type": "code", "client_id": client_id, "redirect_uri": callback,
        "code_challenge": challenge, "code_challenge_method": "S256", "scope": "unapproved",
    })
    error = parse_qs(urlsplit(denied_scope.headers["location"]).query)
    assert error["error"] == ["invalid_scope"] and error["iss"] == [ORIGIN + "/"]
    assert authorized.is_redirect, authorized.text
    target = authorized.headers["location"]
    destination = urlsplit(target)
    expected = urlsplit(ORIGIN)
    if destination.scheme != expected.scheme or destination.netloc != expected.netloc or destination.path != '/connect':
        raise ValueError('Refusing to send credentials to an unexpected sign-in destination.')
    form = await client.get(target)
    callback_origin = urlsplit(callback).scheme + "://" + urlsplit(callback).netloc
    assert "form-action 'self' " + callback_origin in form.headers["content-security-policy"]
    assert "https://other.example" not in form.headers["content-security-policy"]
    assert form.status_code == 200 and 'name="password" type="password"' in form.text
    denied = await client.post(target, data={"username": user, "password": password}, headers={"Origin": "https://other.example"})
    assert denied.status_code == 403
    login = await client.post(target, data={"username": user, "password": password, **({"manage_mail": "yes"} if manage_mail else {})}, headers={"Origin": ORIGIN})
    if "googleusercontent.com" in callback:
        assert login.status_code == 200 and 'http-equiv="refresh"' in login.text
        destination = unescape(re.search(r'<a href="([^"]+)"', login.text)[1])
    else:
        assert login.status_code == 303, login.text
        destination = login.headers["location"]
    response = parse_qs(urlsplit(destination).query)
    assert response["state"] == [state]
    assert response["iss"] == [ORIGIN + "/"]
    request = {"grant_type": "authorization_code", "client_id": client_id,
               "code": response["code"][0], "redirect_uri": callback, "code_verifier": verifier}
    rejected = await client.post("/token", data={**request, "code_verifier": secrets.token_urlsafe(32)})
    assert rejected.status_code == 400
    exchanged = await client.post("/token", data=request)
    assert exchanged.status_code == 200, exchanged.text
    assert (await client.post("/token", data=request)).status_code == 400
    return client_id, exchanged.json()


async def search_mail(client, access=None):
    headers = dict(MCP_HEADERS)
    if access:
        headers["Authorization"] = "Bearer " + access
    return await client.post("/mcp", headers=headers, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "search", "arguments": {"query": "", "limit": 1}},
    })


@contextmanager
def test_database(directory):
    url = os.environ.get("GUC_TEST_DATABASE_URL")
    if not url:
        yield Path(directory) / "mail.sqlite"
        return
    import psycopg
    from psycopg import sql
    # Session-local test schema needs a direct Neon connection.
    parts = urlsplit(url)
    url = urlunsplit(parts._replace(netloc=parts.netloc.replace("-pooler.", ".")))
    schema = "smoke_" + secrets.token_hex(8)
    with psycopg.connect(url, autocommit=True) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    query["options"] = "-csearch_path=" + schema
    try:
        yield urlunsplit(parts._replace(query=urlencode(query)))
    finally:
        with psycopg.connect(url, autocommit=True) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


async def main():
    with TemporaryDirectory() as directory:
        with test_database(directory) as database:
            await check_database(database)


async def check_database(database):
    google_callback = "https://oauth-redirect.googleusercontent.com/r/test-connector"
    accounts = Accounts(database, Fernet.generate_key(), ORIGIN, (google_callback,), allow_loopback_callbacks=True, resource_alias="https://example.edu/mail")
    live = os.environ.get("GUC_LIVE_TEST") == "1"
    app = make_app(accounts, **({} if live else {"verifier": lambda _auth: None}))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
    ) as client:
        short = await client.post('/mail', headers=MCP_HEADERS, json={})
        assert short.status_code == 401
        assert '/.well-known/oauth-protected-resource/mail' in short.headers['www-authenticate']
        assert short.headers['cache-control'] == 'no-store'
        assert (await client.get('/.well-known/oauth-protected-resource/mail')).json()['resource'] == 'https://example.edu/mail'
        assert (await search_mail(client)).status_code == 401
        metadata = (await client.get("/.well-known/oauth-authorization-server")).json()
        assert metadata["authorization_response_iss_parameter_supported"]
        assert metadata["issuer"] == ORIGIN + "/"
        assert (await client.get("/.well-known/oauth-protected-resource/mcp")).status_code == 200
        if live:
            _, tokens = await sign_in(client, *credentials())
            reply = await search_mail(client, tokens["access_token"])
            assert reply.status_code == 200 and reply.json()["result"]["structuredContent"]["results"]
            print("PASS: real GUC login through the sign-in form, then a live mailbox search using its OAuth token.")
            return

        if not live:
            await sign_in(client, "google.test", "synthetic-password", callback=google_callback, resource="https://example.edu/mail")
        client_id, first = await sign_in(client, "student.one", "synthetic-password-one")
        _, second = await sign_in(client, "student.two", "synthetic-password-two")
        with patch("guc_mail.folders", return_value=[("inbox", "Inbox")]), patch(
            "guc_mail.find", side_effect=lambda auth, *_: [{"received": "", "title": auth[0]}],
        ):
            first_reply, second_reply = await asyncio.gather(
                search_mail(client, first["access_token"]), search_mail(client, second["access_token"]),
            )
        for reply, expected in ((first_reply, "student.one"), (second_reply, "student.two")):
            assert reply.status_code == 200, reply.text
            assert reply.json()["result"]["structuredContent"]["results"][0]["title"] == expected, reply.text
        if accounts.postgres:
            with accounts.connection() as db:
                stored = str(db.execute("SELECT data FROM oauth WHERE kind='mailbox'").fetchall()).encode()
        else:
            stored = database.read_bytes()
        assert b"synthetic-password" not in stored
        refresh = {"grant_type": "refresh_token", "client_id": client_id, "refresh_token": first["refresh_token"]}
        renewals = await asyncio.gather(client.post("/token", data=refresh), client.post("/token", data=refresh))
        assert sorted(reply.status_code for reply in renewals) == [200, 400]
        renewed = next(reply for reply in renewals if reply.status_code == 200)
        assert (await search_mail(client, first["access_token"])).status_code == 401
        revoke = await client.post("/revoke", data={"client_id": client_id, "token": renewed.json()["refresh_token"], "client_secret": ""})
        assert revoke.status_code == 200, revoke.text
        assert (await search_mail(client, renewed.json()["access_token"])).status_code == 401
        print("PASS: browser sign-in, PKCE, token replay rejection, two concurrent isolated mailboxes, encryption, refresh, and revocation.")


if __name__ == "__main__":
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(main())
