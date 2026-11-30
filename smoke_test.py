"""Exercise MCP against the live GUC mailbox. --draft saves exactly one unsent email."""
import argparse
import asyncio
import os
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def run(recipient):
    server = StdioServerParameters(
        command=os.sys.executable,
        args=[str(Path(__file__).with_name("guc_mail.py"))],
        env=dict(os.environ),
    )
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert set(tools) == {"search", "fetch", "create_draft"}
        assert tools["search"].annotations.readOnlyHint
        assert not tools["create_draft"].annotations.readOnlyHint

        async def call(name, arguments):
            result = await session.call_tool(name, arguments)
            if result.isError:
                raise RuntimeError(f"{name} failed: {result.content[0].text}")
            return result.structuredContent

        recent = (await call("search", {"query": "", "limit": 3}))["results"]
        assert 0 < len(recent) <= 3
        assert recent == sorted(recent, key=lambda item: item["received"], reverse=True)
        message = await call("fetch", {"id": recent[0]["id"]})
        assert message["id"] == recent[0]["id"] and isinstance(message["text"], str)
        assert (await session.call_tool("search", {"query": "", "limit": 0})).isError
        assert (await session.call_tool("fetch", {"id": "invalid"})).isError
        absent = await call("search", {"query": "gucmailmcpnomatch9e30bfa211d7"})
        assert absent == {"results": []}
        print("PASS: MCP discovery, mailbox search, message retrieval, and invalid inputs.")
        if recipient:
            subject = "GUC Mail connector test"
            body = "Hi Adam,\n\nYour GUC Mail connector saved this draft successfully.\n"
            draft = await call("create_draft", {"to": recipient, "subject": subject, "body": body})
            saved = await call("fetch", {"id": draft["id"]})
            assert draft["status"] == "saved_to_drafts"
            assert saved["title"] == subject and saved["text"].strip() == body.strip()
            assert saved["metadata"]["is_draft"] and recipient in saved["metadata"]["to"]
            print("PASS: An unsent draft was saved and its subject and body were verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", metavar="RECIPIENT")
    asyncio.run(run(parser.parse_args().draft))
