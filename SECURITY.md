# Security

## Read this first
PC Headquarters is a **remote control for a Windows PC**. Anyone who holds your Telegram bot
token *and* your Telegram account can control the PC. Keep these secret:

- `TELEGRAM_TOKEN` and `OPENAI_API_KEY` live only in `.env`. Never commit `.env`, never paste it in an issue.
- Do not share the debug bundle or log files without reading them first.
- Only pair with your own account. The first person who sends the pairing code becomes the owner,
  so pair immediately after installing and never leave the pairing window open on a shared PC.

## Built-in protections
- Owner-only access; everyone else is ignored and you get an alert.
- Confirmation (Allow / Deny) for shutdown, restart, sleep, Safe Mode and non-read-only shell commands.
- The AI shell tool is **off by default**.
- Tokens and keys are removed from logs, Telegram messages and debug bundles.
- Every AI action is written to an audit log.

## Reporting a vulnerability
Please **do not open a public issue**. Use GitHub's private
"Report a vulnerability" form (Security tab), or contact the maintainer privately.
Include the version, steps to reproduce and the impact. We aim to reply within 7 days.

## Supported versions
Only the latest release receives security fixes.
