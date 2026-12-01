# Changelog

All notable changes to ResQ, the Disaster Response Coordination Hub for Gujarat.

The layout follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases follow
[Semantic Versioning](https://semver.org/) (`MAJOR.MINOR.PATCH`).

Versions are created automatically: every merge to `main` gets a new version, starting at `v0.0.1`, and the pull
request title decides whether it is a major, minor or patch step. The one breaking change, on the pull request that
finishes the project, creates `v1.0.0` (see [Versions and releases](README.md#versions-and-releases)). The notes for
each version, generated from its pull requests, are on the
[Releases page](https://github.com/Siddhcreator-1706/IT314_Software_Project/releases). This file is written by hand
and summarises the larger steps.

## [0.0.1] - first release

Everything built from the start of the project on 11 September 2026 up to the first automatic release.

### Added

- **Citizens:** registration and sign-in; reports with a report timeline, location and photo attachments (photo
  metadata removed); replies to information requests, including a corrected location; dashboard, account and password
  pages; withdrawal requests and account deletion; notifications with email copies; a language selector.
- **Dispatch:** dispatcher workspace and live map; incident verification and lifecycle; row-locked dispatching with an
  audit trail; spatial team recommendations; backup team requests; duplicate and related-signal matching; internal
  incident notes; CSV export of the incident and dispatch queues; agency management by supervisors.
- **Field teams:** responder accounts with mandatory two-factor sign-in, a team-isolated API and guided screens from
  acknowledgement to completion.
- **Administration:** staff invitations and account directory with CSV export; disable, re-enable, reset and sign out
  accounts, also several at once; permissions and details editing; session counts, audit history and a system status
  page.
- **Public:** verified incidents on a map limited to Gujarat; relief shelters; safety guidance and public updates;
  About and How-to pages.
- **Ingestion and alerts:** SACHET (NDMA) alerts with labelled fallback data, scheduled runs, social and news signal
  adapters, a signals queue for dispatchers and a public alert layer.
- **Donations:** campaigns, a sandbox gateway and Razorpay Checkout in test mode, webhook, receipts, and handling of
  declined, abandoned and expired payments. No real money moves.
- **AI (advisory only):** triage rules, text and image classifiers, an optional trained scenario model, an optional
  language-model second opinion and summaries, photo analysis, and AI versus human decision analytics.
- **Platform:** PostgreSQL with PostGIS schema and versioned migrations; Docker setup; continuous integration with a
  quality gate and continuous deployment through staging; backup, load-test and scenario scripts.
- **Quality and documentation:** backend, AI and browser tests, adversarial input tests, class and sequence diagrams,
  API contracts, runbooks, a security policy and a code of conduct.

### Security

- Argon2id password hashing, two-factor sign-in for staff and field teams, rotating refresh tokens and account
  lockout.
- Append-only, hash-chained audit log.
- Rate limits against abuse, cleaning of ingested text and limits on ingestion requests.
- Secret scanning, static analysis, dependency audits and container image scans in the pipeline.
