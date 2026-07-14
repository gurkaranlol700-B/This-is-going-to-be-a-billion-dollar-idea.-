# AI Email Agent

A production-quality, autonomous Gmail triage assistant. It polls your inbox, classifies each new
email with Gemini, applies the right Gmail label, and auto-replies to personal messages — with
persistence, retries, and observability the original prototype didn't have.

This started life as an n8n workflow (`gmail bot.json`). That workflow is preserved here as a
**functional specification**, not an architecture: every behavior it defined is intentionally kept,
but the implementation is a from-scratch Python service designed to be reliable enough to run
unattended.

## Architecture

```
Gmail inbox (poll every N seconds)
        │
        ▼
 GmailClient.list_unread_message_ids()
        │  (skip if already in processed_emails table)
        ▼
 GmailClient.get_message()  ──── fetch subject/body + recent thread history
        │
        ▼
 GeminiClient.analyze()  ──── ONE structured-output call:
        │                     { label, confidence, should_reply, reply }
        ▼
 EmailProcessor
   ├─ LabelManager.get_id(label) → GmailClient.add_label()
   ├─ if label.mark_as_read     → GmailClient.mark_as_read()
   ├─ if should_reply eligible  → GmailClient.reply_to_thread()
   └─ crud.record_email() + crud.log_action()   (SQLite)
```

FastAPI runs both the HTTP surface and the poller in a single process: the polling loop is an
`asyncio` task started in the app's `lifespan`, so no separate worker/dyno is needed.

```
app/
├── main.py                  FastAPI app + lifespan (wiring, startup, shutdown)
├── config/                  settings.py (.env) + labels.json (label taxonomy)
├── gmail/                   OAuth2 auth, API client, label create/lookup
├── gemini/                  structured-output client + Pydantic schema
├── prompts/                 classify_and_reply.txt (editable, no code changes needed)
├── services/                email_processor.py (orchestration), poller.py (async loop)
├── database/                SQLAlchemy models, session, dedup/query helpers
├── models/                  Pydantic domain model for a fetched email
├── routers/                 /health, /admin/* observability endpoints
└── utils/                   logging setup, retry decorator
scripts/authorize_gmail.py   one-time local OAuth consent flow
tests/                       pytest suite (mocked Gmail/Gemini, isolated SQLite)
```

## What changed vs. the n8n workflow — and why

The n8n workflow polled Gmail every minute, classified `subject + snippet` into six categories via
a LangChain text classifier backed by Gemini, applied a label per category, and — only for the
"personal" category — generated and sent a reply with a second, separate Gemini call. That behavior
is fully preserved. What's different:

| Issue in the n8n workflow | Fix in this codebase |
|---|---|
| The "Reply to a message" node's `messageId` was a **hardcoded literal** left over from testing — replying on any thread but the one it was recorded against would misbehave. | `GmailClient.reply_to_thread` always uses the triggering message's own ID, fetched dynamically, to build proper `In-Reply-To`/`References` headers. |
| Labels were applied via **opaque, hardcoded `Label_<id>` values** that can't be reversed to human-readable names or reused on another account. | `LabelManager.ensure_labels()` looks labels up by name and **creates them if missing**, on every startup. Portable, self-healing. |
| Classification and reply generation were **two separate Gemini calls**. | `GeminiClient.analyze()` returns `{label, confidence, should_reply, reply}` from a **single** structured, schema-validated call. |
| **No persistence at all** — every run was stateless, so a re-trigger or retry had no protection against double-labeling or double-replying. | `ProcessedEmail.message_id` is unique; `thread_already_replied()` additionally guards replies at the thread level, so a thread is never auto-replied to twice even across restarts. |
| **No retry/error isolation** — any API hiccup could stall or corrupt the workflow. | Every Gmail/Gemini call goes through a bounded, exponential-backoff retry; each email is processed in its own try/except, logged as an `error` row, and the loop moves on. |
| **No thread memory** — replies were generated in a vacuum. | The prompt includes recent prior messages on the thread, so replies don't repeat what was already said. |
| Category names had typos and were unprofessional (`promational`, `clinte`, `shit`). | Cleaned up to `Promotional`, `Client`, `Junk`, etc. — same meaning, config-driven in `app/config/labels.json`, easy to rename or extend without touching code. |

## Email label taxonomy

Defined in [`app/config/labels.json`](app/config/labels.json). Each entry controls the Gmail label
name, the description fed to Gemini for classification, whether it's eligible for auto-reply, and
whether matching mail gets marked as read:

| Label | Auto-reply | Marks as read |
|---|---|---|
| Promotional | No | **Yes** |
| Social | No | No |
| Client | No | No |
| Personal | **Yes** | No |
| Shopping | No | No |
| Junk | No | No |

Only `Personal` emails are eligible for an automatic reply — this mirrors the original workflow's
behavior exactly (consulting/client mail is left for a human to answer) and is enforced in code
(`EmailProcessor`) regardless of what Gemini's `should_reply` flag says, as a safety net.

## Prerequisites

- Python 3.12+
- A Google Cloud project with the **Gmail API** enabled and an OAuth2 **Desktop app** client
  (downloaded as `client_secret.json`)
- A **Gemini API key** (Google AI Studio, free tier)

## Local setup

```bash
python -m venv .venv
.venv\Scripts\activate      # Windows
pip install -r requirements.txt

cp .env.example .env
# edit .env: set GEMINI_API_KEY, and GOOGLE_CLIENT_SECRET_PATH if your
# client_secret.json isn't at the project root

python scripts/authorize_gmail.py
# opens a browser for one-time Gmail consent, writes token.json

uvicorn app.main:app --reload
```

On startup the app will:
1. Create any missing Gmail labels (`Promotional`, `Social`, `Client`, `Personal`, `Shopping`, `Junk`).
2. Create `data/app.db` (SQLite) if it doesn't exist.
3. Start polling your inbox every `POLL_INTERVAL_SECONDS` (default 60).

Check `GET /health` for liveness, and `GET /admin/stats` / `GET /admin/logs/recent` to see what
it's done.

## Configuration reference

All of these live in `.env` (see `.env.example`):

| Variable | Default | Purpose |
|---|---|---|
| `GOOGLE_CLIENT_SECRET_PATH` | `client_secret.json` | OAuth client secret (only needed for the local authorize script) |
| `GMAIL_TOKEN_PATH` | `token.json` | Where the OAuth token is cached on disk |
| `GMAIL_TOKEN_JSON` | _(unset)_ | Full token JSON as a string — takes precedence over the file, for disk-less deployments |
| `GEMINI_API_KEY` | _(required)_ | Gemini API key |
| `GEMINI_MODEL` | `gemini-flash-lite-latest` | Model used for classification + reply drafting. A rolling alias, chosen for its larger free-tier daily quota — pinned versions like `gemini-2.5-flash` get deprecated for new API keys, and the heavier `flash`/`pro` tiers have very small free-tier daily limits |
| `GEMINI_TEMPERATURE` | `0.4` | Sampling temperature |
| `GEMINI_MAX_OUTPUT_TOKENS` | `1024` | Output token cap |
| `POLL_INTERVAL_SECONDS` | `60` | Inbox polling interval |
| `MAX_RETRIES` | `3` | Retry attempts for Gmail/Gemini calls |
| `THREAD_HISTORY_MESSAGES` | `5` | Prior messages included in the reply prompt for thread memory |
| `DATABASE_URL` | `sqlite:///data/app.db` | SQLAlchemy database URL |
| `LOG_LEVEL` | `INFO` | `DEBUG` also enables a `debug.log` file |
| `LOG_DIR` | `app/logs` | Log file directory |
| `EMAIL_SIGNATURE` | _(empty)_ | Optional signature appended to replies |

Label names, descriptions, and per-label auto-reply/mark-as-read policy live in
`app/config/labels.json`. The prompt itself lives in `app/prompts/classify_and_reply.txt`. Neither
requires a code change to edit.

## Deployment (Render)

1. Push this repo to GitHub/GitLab and connect it to Render, or run `render blueprint launch` with
   `render.yaml` in this repo.
2. In the Render dashboard, set the two `sync: false` secrets:
   - `GEMINI_API_KEY`
   - `GMAIL_TOKEN_JSON` — paste the full contents of the `token.json` produced by
     `python scripts/authorize_gmail.py` (run that locally first; Render can't complete an
     interactive OAuth consent flow itself).
3. `render.yaml` provisions a 1 GB persistent disk mounted at `/app/data` — **this is required**,
   since Render's default filesystem is wiped on every redeploy and would otherwise reset dedup
   tracking, replaying every previously-processed email.
4. Render builds the `Dockerfile` and runs `uvicorn app.main:app` on the assigned `$PORT`, with
   `/health` as the health check path.

## Testing

```bash
pytest
```

The suite mocks the Gmail and Gemini clients and runs against an isolated, file-based SQLite
database that's recreated before every test (see `tests/conftest.py`). Covers: structured-output
validation, label creation/reuse, the classify→label→reply orchestration (including the
Client-never-auto-replies rule and dedup-on-repoll), and the FastAPI app's full startup lifespan.

## Troubleshooting

- **`FileNotFoundError: No Gmail token found`** — run `python scripts/authorize_gmail.py`.
- **`invalid_grant` / token refresh failures** — the refresh token was revoked (e.g. you removed
  the app's access in your Google Account). Re-run the authorize script.
- **Gemini quota errors (429)** — the free tier has per-minute/per-day limits; the retry decorator
  will back off and retry automatically, but persistent quota errors will show up in `error.log`
  and as `status=error` rows in `/admin/stats`.
- **A label isn't being auto-created** — check the OAuth scopes; the token must include
  `gmail.modify` and `gmail.send` (both requested by `scripts/authorize_gmail.py` by default). If
  you changed scopes after the fact, delete `token.json` and re-authorize.

## Future improvements

- Swap polling for Gmail push notifications (Cloud Pub/Sub) for near-instant reactions.
- Per-label confidence thresholds with a "Needs Review" fallback label.
- A lightweight admin UI over the existing `/admin/*` endpoints.
- Multi-account support.
- Vector-based long-thread summarization once thread history exceeds the prompt window.
