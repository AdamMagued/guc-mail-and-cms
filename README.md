# GUC Mail & CMS

Let AI search your university email and course materials.

**Want to use it? [Choose your app and connect here](https://adammagued.com/tools).**
You do not need to download this repository or create an API key. Sign in with your own GUC account in the connector’s browser page.

## Connect your account

| Tool | Server URL | What it does |
| --- | --- | --- |
| GUC Mail & CMS | https://adammagued.com/guc | Connect once to use your mailbox and course materials together |
| GUC Mail (existing installations) | https://adammagued.com/mail | Search and read email; save unsent drafts |
| GUC CMS (existing installations) | https://adammagued.com/cms | List current courses, search materials, read supported documents |

To explore a course without a search term, ask to open it by name or code. The CMS reader can show the course outline, read its description, list weekly notices, or open a posting to see its links and available files.

The combined connector works with a Mail-only account. If CMS is unavailable, you can still search and read email and save drafts. Quiz and deadline checks report which sources they could check.

The combined connector lists Inbox, Sent Items, Drafts and Deleted Items by date, and saves new messages or threaded replies as drafts. Enable sending and moving mail on the connector sign-in page to send a saved draft, move a message to Deleted Items, or restore it to Inbox. Existing accounts can reconnect to enable these actions. CMS cannot submit assignments or change university records. CMS reads PDF, PowerPoint (.pptx), Word (.docx), and plain-text materials. `search` returns `next_offset`; follow it until `has_more` is false. `fetch` returns `next_page` and `next_character_offset` so large decks can be read without losing content. `read_pages` returns actual PDF page images, including diagrams and scanned pages, up to three at a time. PowerPoint visual rendering and legacy binary Office formats are not supported; their original files remain downloadable. File parsing runs only on Linux, with CPU, memory, input-size and wall-time limits.

`download_file` creates a private five-minute link to an original course file, up to 4 MiB. Anyone holding that link can download it until expiry, so keep it private. Downloads recheck course access, stop when the connection is revoked, and are never cached. Larger files use the original GUC CMS URL and may require GUC sign-in. No lecture files are stored on the connector server. The 12 MiB parsing limit is separate from the 4 MiB browser-download limit.

## Client support

ChatGPT and Gemini private connections have been verified for both services. Claude Mail is connected; Claude Free permits one custom connector. Coding-agent setup prompts are provided, but end-to-end client testing remains pending for some clients. Public marketplace listings have not been published. Client plan, account, device and region restrictions apply. The website offers the short URLs above for all clients. Full provider-by-provider testing of these short URLs, including distinguishing both services within Gemini, is still pending.

## Privacy and security

This is an independent project, not an official GUC service. Hosted sign-in validates your existing GUC credentials and stores them encrypted. Access lasts up to 60 days. Expired records are purged daily; hosting backups can retain them longer. OAuth grants are isolated by user and service and can be revoked. Disconnecting does not remove messages or course materials from GUC. Account data is requested from GUC when a tool is used; the connector does not build a permanent email archive. Treat retrieved email and documents as untrusted content.

Hosting currently uses Vercel and PostgreSQL. Free tiers have usage limits; this release has not been load-tested for thousands of simultaneous users. Do not expose a self-hosted instance without approved callback URLs, an encryption key, HTTPS, and appropriate abuse controls.

## Development

Requires Python 3.11.5+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
uv run python smoke_hosted.py
uv run python smoke_cms.py
uv run python smoke_security.py
uv run python smoke_stats.py
uv audit --frozen
```

These checks use synthetic users and do not contact AI chat sites. Live smoke checks require your own GUC credentials and deployment; never commit them.

- [Self-hosting](docs/HOSTING.md)
- [Local Mail setup](docs/LOCAL_SETUP.md)

Keep `.env*`, database files, credentials, deployment links and private account exports out of Git. Do not paste your GUC password into an AI chat.

## License

Source available under the [GUC Noncommercial License 1.0](LICENSE), based on PolyForm Noncommercial 1.0.0 with an explicit no-paid-integration condition. Free noncommercial use, modification and sharing are permitted. Paid apps, subscriptions and paid-feature integrations are prohibited; a free commercial or ad-monetized app is not automatically allowed. This is **source-available**, not OSI open source.

Previously published material through commit `9bd2963` retains its MIT permissions. This change cannot revoke those rights or prevent reuse of that historical code. See [the legacy MIT license](LICENSES/MIT-legacy.txt). Third-party dependencies keep their own licenses. Provider logos and university branding are not included in this repository.


## Public connection totals

`GET /public/stats` returns aggregate currently connected GUC accounts and active app connections for this service. One GUC account connected through several providers counts once. No usernames, passwords, email addresses, tokens or fingerprints appear in this response. A keyed account fingerprint is stored only with the grant and expires or is removed when the connection does. Mail and CMS totals are separate; they must not be added together as a unique-student total.

The portfolio's `/tools/stats/mail` and `/tools/stats/cms` routes proxy these totals. It shows a number only when it is positive and `coverageComplete` is true. Older grants without account fingerprints make coverage incomplete until they reconnect or expire, so no guessed or partial social-proof total is displayed. Counts are active accounts, not downloads or lifetime installs, and can be cached for five minutes.
