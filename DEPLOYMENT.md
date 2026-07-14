# Deployment Guide — Render (free, 24/7)

This runs the agent on Render's free tier so it keeps working when your PC is off.
Because free instances have no persistent disk and sleep when idle, two things make
it safe and continuous:

- **Restart-proof dedup:** every processed email is stamped with a hidden Gmail
  label (`AI-Processed`) and excluded from future polls — so a wiped filesystem
  never causes a re-label or double-reply.
- **Keep-alive ping:** a free uptime monitor hits `/health` every ~10 min so the
  instance doesn't sleep.

Follow the steps in order. Steps marked **[you]** only you can do (accounts/dashboards).

---

## 1. Push the code to GitHub **[you]**

The repo is already initialized and committed locally (no secrets are included —
`.env`, `token.json`, and `client_secret*.json` are gitignored).

1. Go to https://github.com/new and create a **new empty repo** (e.g. `ai-email-agent`).
   - Do **not** add a README/.gitignore/license (the repo already has them).
   - Public repo is fine (no secrets are committed).
2. Copy the repo URL GitHub shows you, then run these in the project folder:

```bash
git remote add origin https://github.com/<your-username>/ai-email-agent.git
git branch -M main
git push -u origin main
```

If git asks you to sign in, use your GitHub username + a **Personal Access Token**
(GitHub → Settings → Developer settings → Tokens) as the password.

---

## 2. Make your Gmail login token permanent **[you]**

By default the Google OAuth app is in "Testing" mode, where the login token expires
after 7 days. Flip it to Production so the agent runs indefinitely:

1. Go to https://console.cloud.google.com/apis/credentials/consent
2. Make sure the project selected (top bar) is the one your `client_secret` belongs
   to — **`n8n4-474210`**.
3. Under **Publishing status**, click **"Publish app"** → confirm **"Push to production"**.
   - You may see an "unverified app" note — that's fine; it still works for your own
     account, and the login token will no longer expire.

---

## 3. Deploy on Render **[you]**

1. Create a free account at https://render.com (sign in with GitHub — easiest).
2. Click **New +** → **Blueprint**.
3. Select the `ai-email-agent` repo you just pushed. Render reads `render.yaml`
   automatically and shows one web service on the **free** plan.
4. Click **Apply**. The first build will fail or wait until you add the two secrets
   in the next step — that's expected.

---

## 4. Add the two secrets in Render **[you]**

In the Render service → **Environment** tab, set the two values marked `sync: false`:

- **`GEMINI_API_KEY`** — your Gemini API key.
- **`GMAIL_TOKEN_JSON`** — open the file `token.json` in this project, copy its
  **entire contents** (the whole `{ ... }` line), and paste it as the value. This
  token already embeds the OAuth client id/secret + refresh token, so nothing else
  is needed for Gmail auth on the server.

Everything else (model, poll interval, etc.) is already set from `render.yaml`.

Click **Save** / **Manual Deploy → Deploy latest commit**. When it's live, open the
service URL and add `/health` — you should see `{"status":"ok"}`.

---

## 5. Keep it awake (free) **[you]**

Free Render instances sleep after ~15 min idle. A free pinger keeps it up:

1. Create a free account at https://uptimerobot.com
2. **Add New Monitor** → type **HTTP(s)** → URL = `https://<your-service>.onrender.com/health`
   → interval **5 minutes** → Create.

That's it — the agent now polls your inbox continuously and survives restarts.

---

## Verifying it works

- `https://<your-service>.onrender.com/health` → `{"status":"ok"}`
- `https://<your-service>.onrender.com/admin/stats` → processed/replied counts
- Send yourself a personal email from another address → within a minute or two it
  gets the **Personal** label and an auto-reply (check your Sent folder).

## Notes & limits

- **Gemini free tier is limited per day.** The Gmail-category fast-path keeps usage
  low (only Primary/Personal mail hits Gemini), but a huge burst of personal mail
  could still hit the daily cap; those emails are retried automatically later.
- **SQLite history resets on redeploy** on the free plan (no disk). That only affects
  the `/admin` history/stats view — dedup and reply-safety live in Gmail, not SQLite.
- **Rotate your Gemini key** if it was ever shared in plain text.
- To upgrade to always-on with no keep-alive and persistent history, switch the
  Render plan to a paid instance and re-add a `disk:` block in `render.yaml`.
