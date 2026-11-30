# Security

Please report vulnerabilities privately through [GitHub private vulnerability reporting](https://github.com/AdamMagued/guc-mail-and-cms/security/advisories/new). Do not post passwords, mail, tokens or student materials in public issues.

## Review scope

The December 2026 release received independent code reviews of the hosted OAuth architecture, Mail/CMS tools, public alias routing, portfolio rendering, deployment exclusions and publication contents. Findings prompted shared account throttles, bounded registration, refresh-family replay revocation, scheduled credential cleanup, dependency updates, safer URL normalization and bounded Linux PDF parsing.

Validation includes synthetic OAuth/security/CMS checks; disposable PostgreSQL isolation/cleanup checks; a Linux container PDF parsing check; dependency advisory scanning; and secret scanning. The portfolio’s 15 existing commits were also scanned before release. The connector repository starts with a new, source-only history and contains no imported local deployment history.

This is not a third-party penetration-test certification or a guarantee that vulnerabilities are absent. Network denial of service, shared-IP throttling, third-party provider changes, credential-based university integration, provider backups and serverless/database throughput remain operational risks. The service has not been load-tested for thousands of simultaneous students. Run cleanup reliably, protect and back up encryption keys separately, monitor quotas, and re-run dependency and secret scans when making changes.

## Boundaries

Mail only searches, reads and saves unsent drafts. CMS only lists and reads authorized courses/materials. Neither service shares grants with the other. Retrieval results remain untrusted data; an AI client may still follow malicious instructions in email/documents unless it enforces its own instruction boundaries. PDF parsing runs with resource limits but is not a full filesystem/network sandbox.

Server-side revocation deletes live grant credentials and tokens. Removing a connector in a client only causes immediate server revocation when the client calls the OAuth revocation endpoint; otherwise access expires normally. Expired records are purged daily and through routine writes. Hosting backups may retain encrypted data longer according to provider settings.
