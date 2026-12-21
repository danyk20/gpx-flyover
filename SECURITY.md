# Security policy

## Supported versions

gpxflyover is in early development. Security fixes are made on the latest `main` only.

## Reporting a vulnerability

Please do not open a public issue. Once the repository is hosted on GitHub, use **private vulnerability reporting**
(Security tab → "Report a vulnerability"); otherwise contact the maintainer directly. Include steps to reproduce and
the affected version or commit.

## Secrets and tokens

* Access tokens (`CESIUM_ION_TOKEN`, `GOOGLE_MAPS_API_KEY`) belong in `.env`, which is git-ignored and blocked by a
  pre-commit hook.
* The renderer hands tokens to the browser only through Playwright's `page.evaluate`; they never appear in URLs,
  logs, run manifests or rendered files.
* If a token was exposed, revoke it in the provider's console (Cesium ion → Access Tokens, Google Cloud →
  Credentials) and create a new one.
