# GUC Mail & CMS

Let AI search your university email and course materials.

**Want to use it? [Choose your app and connect here](https://adammagued.com/tools).**
You do not need to download this repository or create an API key. Sign in with your own GUC account in the connector’s browser page.

## Connectors

| Tool | Server URL | What it does |
| --- | --- | --- |
| GUC Mail | https://adammagued.com/mail | Search and read email; save unsent drafts |
| GUC CMS | https://adammagued.com/cms | List current courses, search materials, read supported documents |

Mail cannot send email. CMS cannot submit assignments or change university records. PDF extraction supports text PDFs within configured size and page limits; scanned documents may not return text. PDF extraction runs only on Linux with CPU, memory and wall-time limits; unsupported hosts return a download link.

## Client support

ChatGPT and Gemini private connections have been verified for both services. Claude Mail is connected; Claude Free permits one custom connector. Coding-agent setup prompts are provided, but end-to-end client testing remains pending for some clients. Public marketplace listings have not been published. Client plan, account, device and region restrictions apply. Gemini setup currently uses the separately verified direct endpoints (`https://guc-mail-connector.vercel.app/mcp` and `https://guc-cms-connector.vercel.app/mcp`); the website copies the appropriate URL automatically. Other clients use the short URLs above.

## Privacy and security

This is an independent project, not an official GUC service. Hosted sign-in validates your existing GUC credentials and stores them encrypted. Access lasts up to 30 days. Expired records are purged daily; hosting backups can retain them longer. OAuth grants are isolated by user and service and can be revoked. Disconnecting does not remove messages or course materials from GUC. Account data is requested from GUC when a tool is used; the connector does not build a permanent email archive. Treat retrieved email and documents as untrusted content.

Hosting currently uses Vercel and PostgreSQL. Free tiers have usage limits; this release has not been load-tested for thousands of simultaneous users. Do not expose a self-hosted instance without approved callback URLs, an encryption key, HTTPS, and appropriate abuse controls.

## Development

Requires Python 3.11.5+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
uv run python smoke_hosted.py
uv run python smoke_cms.py
uv run python smoke_security.py
uv audit --frozen
```

These checks use synthetic users and do not contact AI chat sites. Live smoke checks require your own GUC credentials and deployment; never commit them.

- [Self-hosting](docs/HOSTING.md)
- [Local Mail setup](docs/LOCAL_SETUP.md)

Keep `.env*`, database files, credentials, deployment links and private account exports out of Git. Do not paste your GUC password into an AI chat.

## License

MIT. Provider logos and university branding are not included in this repository.
