"""Verify how mail actions are exposed and executed without touching a real mailbox."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree.ElementTree import Element

import httpx
from cryptography.fernet import Fernet
from guc_mail import NS, add
from hosted_mail import Accounts, make_app
from smoke_hosted import MCP_HEADERS, ORIGIN, sign_in


async def main():
    operations = []
    is_draft = True
    has_sent_folder = True

    def exchange(auth, operation, build, **attrs):
        assert auth == ("student", "synthetic")
        req, response = Element("request"), Element("response")
        build(req)
        operations.append(operation)
        if operation in ("GetItem", "CreateItem", "MoveItem"):
            message = add(add(response, "m:Items"), "t:Message")
            add(message, "t:ItemId", Id="selected", ChangeKey="current")
            add(message, "t:IsDraft", "true" if is_draft else "false")
        if operation == "GetFolder":
            assert req.find("m:FolderIds/t:DistinguishedFolderId", NS).attrib == {"Id": "sentitems"}
            if has_sent_folder:
                folder = add(add(response, "m:Folders"), "t:Folder")
                add(folder, "t:FolderId", Id="resolved-sent-folder")
        elif operation == "SendItem":
            assert req.find("m:ItemIds/t:ItemId", NS).attrib == {"Id": "selected", "ChangeKey": "current"}
            assert req.find("m:SavedItemFolderId/t:FolderId", NS).attrib == {"Id": "resolved-sent-folder"}
            assert attrs["SaveItemToFolder"] == "true"
        elif operation == "MoveItem":
            assert req.find("m:ToFolderId/t:DistinguishedFolderId", NS).get("Id") in ("deleteditems", "inbox")
        elif operation == "CreateItem":
            assert attrs["MessageDisposition"] == "SaveOnly"
            assert req.find("m:SavedItemFolderId/t:DistinguishedFolderId", NS).get("Id") == "drafts"
            assert req.find(".//t:ReplyToItem/t:ReferenceItemId", NS) is not None or len(req.findall(".//t:ToRecipients/t:Mailbox", NS)) == 2
        return response

    with TemporaryDirectory() as tmp:
        endpoint = ORIGIN + "/guc"
        accounts = Accounts(Path(tmp)/"db", Fernet.generate_key(), ORIGIN, (), True, service="guc", resource_alias=endpoint)
        app = make_app(accounts, verifier=lambda auth: None)
        async with app.router.lifespan_context(app), httpx.AsyncClient(base_url=ORIGIN, transport=httpx.ASGITransport(app=app)) as client:
            async def call(name, **arguments):
                resp = await client.post("/guc", headers={**MCP_HEADERS, "Authorization": "Bearer "+tokens["access_token"]},
                    json={"jsonrpc":"2.0", "id":1, "method":"tools/call", "params":{"name":name,"arguments":arguments}})
                return resp.json()["result"]
            with patch("guc_mail.request", side_effect=exchange):
                _, tokens = await sign_in(client, "student", "synthetic", scope="guc", resource=endpoint)
                listing = await client.post("/guc", headers={**MCP_HEADERS, "Authorization": "Bearer " + tokens["access_token"]},
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
                tools = {tool["name"]: tool["annotations"] for tool in listing.json()["result"]["tools"]}
                for name in ("send_mail", "move_mail"):
                    assert tools[name]["readOnlyHint"] is False and tools[name]["destructiveHint"] is True
                assert not (await call("create_draft",to=["one@example.org","two@example.org"],subject="Quiz",body="Hello"))["isError"]
                assert not (await call("draft_reply",id="original",body="Thanks"))["isError"]
                assert not (await call("send_mail",draft_id="selected"))["isError"]
                has_sent_folder = False
                assert (await call("send_mail",draft_id="selected"))["isError"]
                is_draft = False
                assert (await call("send_mail",draft_id="selected"))["isError"]
                for folder in ("deleted","inbox"):
                    assert not (await call("move_mail",id="selected",destination=folder))["isError"]
                assert operations == ["CreateItem", "CreateItem", "GetItem", "GetFolder", "SendItem",
                                      "GetItem", "GetFolder", "GetItem", "MoveItem", "MoveItem"]
    print("PASS write annotations, draft, reply, send, non-draft refusal, trash and restore after ordinary login")


if __name__ == "__main__":
    asyncio.run(main())
