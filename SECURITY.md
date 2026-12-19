# Security Policy

## Supported versions

Melorin's first release is `v0.1.0`. Security fixes are made on the latest release line only and ship as a new patch tag.

| Version | Security fixes |
| --- | --- |
| Latest `v0.1.x` release | Yes |
| Older tags, `main` snapshots and unreleased commits | No |

Do not assume that an unreleased commit is suitable for production use.

## Reporting a vulnerability

Please do **not** report suspected vulnerabilities in a public GitHub issue, discussion, pull request, or social post.

Use GitHub's private vulnerability reporting for this repository:

1. Open the repository's **Security** tab.
2. Select **Advisories** and choose **Report a vulnerability**.
3. Include the affected commit or release, impact, prerequisites, and a minimal reproduction.
4. Redact real customer data, credentials, tokens, payment details, and production hostnames.

If the private reporting action is not available, use the maintainer contact published on the GitHub profile to request a private reporting channel. Do not send exploit details in a public issue.

## What to include

A useful report includes:
- A concise impact statement and affected component.
- The exact commit SHA, release, or image tag.
- Reproduction steps and safe proof-of-concept details.
- Any relevant logs with secrets and personal data removed.
- Whether the issue is reproducible on the default branch.

Please avoid destructive testing, accessing other users' data, or testing third-party provider infrastructure without explicit authorization.

## Coordinated disclosure

The maintainer will review reports, confirm scope and severity, and coordinate a fix and disclosure timeline with the reporter. Please allow time for triage and remediation before publishing technical details. No fixed response or remediation SLA is promised until a formal support policy is published.
