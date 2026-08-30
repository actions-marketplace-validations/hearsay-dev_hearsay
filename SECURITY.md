# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 0.2.x | ✅ |
| < 0.2 | ❌ |

## Reporting a vulnerability

hearsay runs `git` and parses repository content. Attack surface worth
reporting: command injection via crafted paths/refs, regex
denial-of-service via crafted PR descriptions, or anything that makes
`hearsay gate` exit 0 on a repository it should have failed.

**Please do not open a public issue for an exploitable bug.** Email
**security@hearsay.dev** with reproduction steps. Expect a response within
7 days, and credit in the changelog unless you prefer otherwise.

## What is explicitly out of scope

- "hearsay reads the repository you point it at" — that is the product.
- Verdict quality disputes: use the false-positive issue template, not
  security reports.
