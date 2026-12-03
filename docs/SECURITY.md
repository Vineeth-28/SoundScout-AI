# Security

## Authentication

- **Mechanism:** HTTP Basic auth on every route except `/health`.
- **Implementation:** `@requires_auth` decorator in `app/main.py`, using
  `hmac.compare_digest` for constant-time credential comparison.
- **Credentials:** `DASHBOARD_USER` / `DASHBOARD_PASSWORD` from `.env`.
- **Fail-closed:** if `DASHBOARD_PASSWORD` is unset, protected routes return
  **503** rather than serving an unauthenticated UI.
- **Transport:** HTTPS only, terminated by Caddy. The app itself binds to
  `127.0.0.1`, so Basic auth credentials never traverse a plaintext public link.

## Login rate limiting

`app/security.py` (`LoginRateLimiter`) is wired into `requires_auth`:

| Setting | Default |
|---|---|
| Attempts per window | 10 (`DASHBOARD_MAX_LOGIN_ATTEMPTS`) |
| Window | 300s (`DASHBOARD_LOGIN_WINDOW_SECONDS`) |
| Lockout | 900s (`DASHBOARD_LOCKOUT_SECONDS`) |

Exceeding the limit returns **HTTP 429** with `Retry-After`.

**Client IP resolution:** the limiter uses the **last** `X-Forwarded-For` entry
(the address Caddy observed). A client-supplied *first* entry is spoofable, so it
is deliberately ignored. Falls back to `remote_addr`.

## Security logging

- Events append to `logs/security.log` via a `RotatingFileHandler` (1 MB × 5).
- Records only `event`, `ip`, `user`, `detail` — sanitised to prevent newline
  injection.
- **Passwords and API keys are never written.** Notification logs additionally
  pass through `redact_secrets()`, which scrubs token-shaped strings (including
  exception messages that embed request URLs).

## Secrets management

| Secret | Location | Protections |
|---|---|---|
| OpenRouter API key | `.env` | git-ignored; never logged; key redacted in client `__repr__` |
| Dashboard password | `.env` | git-ignored; never logged; constant-time compare |
| Telegram bot token | `.env` | git-ignored; set only via hidden `getpass`; redacted from logs |
| SMTP password | `.env` | git-ignored; unused for reports |
| SearXNG secret key | `searxng/.env` + `searxng/config/settings.yml` | git-ignored; example provided with placeholder |

Rules the project follows:

- Never pass secrets on a command line (visible in `ps`).
- Never accept a token through chat.
- Never commit `.env`, `backups/`, `logs/`, `*.db`, or `searxng/config/settings.yml`.
- Backups may contain plaintext `.env` copies — they are git-ignored deliberately.
- If a secret is ever committed, **stop**, rotate it, and rewrite history before
  pushing.

## API security

- All API routes require auth except `/health`.
- Inputs are coerced defensively (`int(...)` in try/except, whitelists for
  `kind`/`status`/`sort`); SQL uses parameter binding throughout — no string
  interpolation of user values.
- The radar denylist is enforced **server-side before any fetch**, so a crafted
  query cannot make the server retrieve a blocked domain.
- `POST /api/run` and `POST /api/radar/scan` are spawn endpoints; both are
  single-flight (flock / status check) so they cannot be used to fork-bomb.

## Data protection

- The database contains only public web metadata the owner collected — no user
  accounts, no PII, no credentials.
- The app stores no session cookies beyond Basic auth.
- No third-party analytics, no CDN, no external asset loading.
- Outbound data leaves the host only via: SearXNG (local), OpenRouter (page text
  for classification), Telegram (digest text), and page fetches to public sites.

## Network exposure

| Surface | Exposure | Notes |
|---|---|---|
| Caddy 80/443 | Public | TLS, the only entry point |
| Flask 8000 | Loopback | Must never bind `0.0.0.0` |
| SearXNG 8888 | Loopback | Internal only |
| SSH | Host-managed | Outside this project |

## Known security debt / open items

| Item | Status |
|---|---|
| Confirm the previously screenshot-exposed OpenRouter key was revoked | **Owner action, unverified** |
| Confirm the dashboard Basic Auth password was rotated | **Owner action, unverified** |
| Restrict dashboard access to Tailscale only | **Not implemented** — requires the owner's PC enrolled in the tailnet; must not be enabled until access is verified or the owner would be locked out |
| Backups containing plaintext secrets | Present under `backups/`; git-ignored. Recommend deleting after rotation |
| No CSRF tokens | Accepted: single-owner Basic-auth app with no cookie sessions |

## Supply chain

- Two runtime dependencies (`requests`, `Flask`) with loose-but-major-pinned
  ranges; installed into a local venv.
- No lockfile is committed, so installs are not byte-reproducible. **Not
  verified** against a dependency-confusion or CVE audit.
- The frontend has no npm dependencies at all, which removes an entire class of
  supply-chain risk.