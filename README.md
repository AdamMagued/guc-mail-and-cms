# GUC Mail

Search your GUC student mailbox, read messages, and save email drafts from an MCP client. The connector talks directly to GUC's Exchange server. The hosted GUC Mail & CMS connector also lists Inbox, Sent Items, Drafts and Deleted Items by date. Opt in on its connection page to send saved drafts or move messages to Deleted Items and restore them to Inbox. Existing connections can reconnect to enable these actions.

## Local install

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/). On Linux, use a desktop with an unlocked Secret Service or KWallet keyring.
2. Extract the release into a permanent folder. Open `install.command` on macOS or `install.cmd` on Windows, then follow the prompts. You can also run this command from the extracted folder with your GUC webmail username and the clients you want. Omit client names to store the password and configure a client manually.

   ```sh
   uv run --locked setup_local.py YOUR_GUC_USERNAME antigravity codex claude-code
   ```

   Other supported options are `gemini-cli` and `claude-desktop` (macOS and Windows). The relevant client must already be installed. CLI clients need to be available on PATH. Enter your GUC password at the hidden prompt. It goes into your system keyring. Restart or reload the client after setup. Gemini CLI requires a trusted workspace before it runs local MCP tools.

3. In your client, enable **GUC Mail**. Example queries you can type yourself include “Find email about registration” and “Show my latest emails from the registrar.” A draft request creates an item under Drafts for you to review.

To update your password, run `uv run --locked setup_local.py YOUR_GUC_USERNAME --password-only`. To remove access, remove the `guc-mail-mcp` entry from your client and delete its password entry from the system keyring. Codex and Claude Code provide `mcp remove` commands.

## Browser clients

See [Hosted GUC Mail](HOSTING.md) for the multi-user connector, sign-in tests, and public deployment steps.

- **ChatGPT web** can connect to a private instance through an [OpenAI Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels). The tunnel client needs a tunnel ID and a Platform runtime key with Tunnels Use access. Run the connector over stdio with `GUC_USERNAME` in its environment,. In ChatGPT, open Plugins, choose Add custom MCP server, and select Tunnel. Keep the tunnel private to your own workspace and keep the machine online while using it.
- **Claude web** and **Gemini web** require a reachable HTTPS endpoint. The hosted connector implements OAuth, per-user mailbox isolation, and encrypted credential storage. It needs a public deployment before those browser clients can connect. [Claude custom connectors](https://support.anthropic.com/en/articles/11175166-about-custom-integrations-using-remote-mcp) depend on plan access. [Gemini custom apps](https://support.google.com/gemini/answer/17209137) also have account and region requirements.
- **Public distribution** can start with a downloadable GitHub Release linked from your portfolio. GitHub counts downloads per uploaded file. A browser listing can follow once a hosted version is ready for users to connect their own mailboxes through [OpenAI's submission process](https://developers.openai.com/plugins/deploy/submission).

## Scope and verification

Search uses the primary Exchange mailbox and its mail folders, including Sent, Drafts, and Deleted Items where present. Matching follows Exchange search syntax. Search returns up to 50 results, newest first. Message retrieval includes plain-text bodies and attachment metadata. Attachment files, separate archive mailboxes, and shared mailboxes are outside this release.

Run `uv run --locked smoke_test.py` with `GUC_USERNAME` set to test discovery, live search, and retrieval. Add `--draft EMAIL_ADDRESS` to save and verify one real unsent draft.

## GUC CMS

The read-only CMS connector is implemented in `guc_cms.py`. It lists current courses, searches material listings and announcements, and reads PDFs or text-based files. For local stdio use `uv run --locked guc_cms.py` with the existing GUC credential setup. Hosted OAuth setup and limits are documented in `HOSTING.md`. Run `uv run --locked smoke_cms.py` for the isolation and parsing checks.

## Source license

Source available under the [GUC Noncommercial License 1.0](LICENSE), based on PolyForm Noncommercial 1.0.0 with an explicit no-paid-integration condition. Free noncommercial use, modification and sharing are permitted. Paid apps, subscriptions and paid-feature integrations are prohibited; a free commercial or ad-monetized app is not automatically allowed. This is **source-available**, not OSI open source.

Previously published material through commit `9bd2963` retains its MIT permissions. This change cannot revoke those rights or prevent reuse of that historical code. See [the legacy MIT license](LICENSES/MIT-legacy.txt). Third-party dependencies keep their own licenses. Provider logos and university branding are not included in this repository.
