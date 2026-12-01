"""Exercise transient Exchange errors and sign-in recovery using fake accounts."""
import asyncio
import base64
import hashlib
import logging
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx
import requests
from cryptography.fernet import Fernet

from guc_mail import ExchangeUnavailable, NS, request
from hosted_mail import Accounts, key, make_app
from smoke_hosted import CALLBACK, ORIGIN, search_mail, sign_in


def exchange_transport():
    response = MagicMock(status_code=200)
    response.__enter__.return_value = response
    response.iter_content.return_value = iter([
        f'<r><m:ResponseMessages xmlns:m="{NS["m"]}"><m:Result ResponseClass="Success"/></m:ResponseMessages></r>'.encode(),
    ])
    with patch("requests.Session") as session, patch("guc_mail.time.sleep") as sleep:
        post = session.return_value.__enter__.return_value.post
        post.side_effect = [requests.ReadTimeout(), response]
        assert request(("student", "password"), "GetFolder", lambda _: None).get("ResponseClass") == "Success"
        assert post.call_count == 2 and sleep.call_count == 1
        for operation, error, expected, expected_calls in [
            ("GetFolder", requests.ConnectTimeout(), ExchangeUnavailable, 2),
            ("GetFolder", requests.exceptions.SSLError(), ExchangeUnavailable, 1),
            ("CreateItem", requests.ReadTimeout(), ExchangeUnavailable, 1),
        ]:
            post.reset_mock()
            post.side_effect = error
            try:
                request(("student", "password"), operation, lambda _: None)
            except expected:
                pass
            else:
                raise AssertionError("Expected an Exchange error")
            assert post.call_count == expected_calls
        post.reset_mock()
        rejected = MagicMock(status_code=401)
        rejected.__enter__.return_value = rejected
        post.side_effect = [rejected]
        try:
            request(("student", "password"), "GetFolder", lambda _: None)
        except ValueError as error:
            assert "rejected" in str(error)
        else:
            raise AssertionError("Rejected credentials appeared to succeed")
        assert post.call_count == 1


async def reconnect():
    started, release = Event(), Event()

    def verify(auth):
        if auth[1] == "temporary-failure":
            raise ExchangeUnavailable("GUC Exchange couldn't be reached. Try again.")
        if auth[1] == "slow":
            started.set()
            assert release.wait(5)

    with TemporaryDirectory() as directory:
        accounts = Accounts(Path(directory) / "test.sqlite", Fernet.generate_key(), ORIGIN, (), True)
        app = make_app(accounts, verifier=verify)
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
        ) as client:
            client_id, first = await sign_in(client, "student", "synthetic")
            assert (await client.post("/revoke", data={
                "client_id": client_id, "client_secret": "", "token": first["refresh_token"],
            })).status_code == 200
            assert (await search_mail(client, first["access_token"])).status_code == 401
            verifier = secrets.token_urlsafe(32)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")

            async def start():
                response = await client.get("/authorize", params={
                    "response_type": "code", "client_id": client_id, "redirect_uri": CALLBACK,
                    "code_challenge": challenge, "code_challenge_method": "S256", "scope": "mail",
                })
                assert response.is_redirect and (await client.get(response.headers["location"])).status_code == 200
                return response.headers["location"]

            async def submit(target, password):
                return await client.post(target, headers={"Origin": ORIGIN},
                                         data={"username": "student", "password": password})

            target = await start()
            error = await submit(target, "temporary-failure")
            assert error.status_code == 503 and "Please try again" in error.text
            assert "temporary-failure" not in error.text
            pending = asyncio.create_task(submit(target, "slow"))
            try:
                assert await asyncio.to_thread(started.wait, 5)
                assert (await submit(target, "synthetic")).status_code == 409
            finally:
                release.set()
            completed = await pending
            assert completed.status_code == 303
            code = parse_qs(urlsplit(completed.headers["location"]).query)["code"][0]
            exchanged = await client.post("/token", data={
                "grant_type": "authorization_code", "client_id": client_id, "code": code,
                "redirect_uri": CALLBACK, "code_verifier": verifier,
            })
            assert exchanged.status_code == 200
            assert exchanged.json()["access_token"] != first["access_token"]
            assert (await client.get(target)).status_code == 400
            expired = await start()
            flow = parse_qs(urlsplit(expired).query)["flow"][0]
            with accounts.transaction() as db:
                db.execute("UPDATE oauth SET expires=0 WHERE kind='flow' AND id=?", (key(flow),))
            page = await submit(expired, "synthetic")
            assert page.status_code == 400 and "<h1>Sign-in link expired</h1>" in page.text
            assert "<form" not in page.text


if __name__ == "__main__":
    logging.getLogger("httpx").setLevel(logging.WARNING)
    exchange_transport()
    asyncio.run(reconnect())
    print("PASS: transient Exchange retry, no draft or credential retries, revoke and reconnect, duplicate submission, expired flow.")
