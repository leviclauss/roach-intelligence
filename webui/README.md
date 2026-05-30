# roach-intelligence — pipeline web UI (v1)

A small, authenticated web app for two collaborators to manage research docs and
turn them into compliant X post drafts. It is a **thin UI over the existing
pipeline scripts** — all compliance/quality rules live in `scripts/lint.py` and
`scripts/transform.py` and are surfaced here, never re-implemented.

It does **not** post to X and never schedules anything. Posting stays manual,
exactly as CLAUDE.md requires.

## Architecture

```
Streamlit app (app.py)
        │ imports
webui/core.py          ← the reusable seam (file I/O + transform + lint_text)
        │ imports
scripts/transform.py + scripts/lint.py   ← the rules, unchanged
```

`core.py` is the single integration point. A future v2 (FastAPI + React/Monaco
live-linting editor) reuses the exact same `core.py`/`lint_text()` surface — only
the presentation layer changes.

## What it does

- Upload research docs (`.md` / `.txt`) into the data dir.
- See extracted **candidate** support lines + risks for each doc.
- **Transform** a doc into a draft following the template.
- Edit the draft with **live linting** (errors/warnings update as you type).
- **Low-liquidity strict mode**: when the ticker is in
  `config/low_liquidity_tickers.txt`, the panel turns red and every warning is a
  hard failure — mirroring the linter.
- **Disclosure gate**: the position is chosen from three exact values
  (`none.` / `long $TICKER` / `short $TICKER`). It is *never* auto-filled, and the
  `[FILL]` placeholder can't survive to a "ready" draft.
- When lint is green and no scaffolding remains, you get a clean, copy-ready post.
  There is no post button — you copy and post to X yourself.

A draft's sidebar status is derived from its real content:
⚪ no draft · 📝 drafting · 🔒 needs disclosure · ❌ lint failing · ✅ ready.

## Local development

```bash
pip install -r webui/requirements.txt

# Easiest: skip auth locally.
AUTH_DISABLED=1 streamlit run webui/app.py

# Or exercise the real Google login locally:
cp webui/.streamlit/secrets.toml.example webui/.streamlit/secrets.toml
# ...fill in client_id/secret/cookie_secret, add http://localhost:8501/oauth2callback
#    as an authorized redirect URI on the Google OAuth client...
ALLOWED_EMAILS="you@gmail.com,partner@gmail.com" streamlit run webui/app.py
```

Locally `DATA_DIR` defaults to the repo root, so the app reads/writes the repo's
own `./research` and `./output`.

## Deploy to Fly.io

You'll need the [`flyctl`](https://fly.io/docs/flyctl/install/) CLI and a Google
OAuth client. (I can't run these for you — they need your accounts.)

**1. Create the Google OAuth client**
- Go to https://console.cloud.google.com/apis/credentials → *Create credentials*
  → *OAuth client ID* → *Web application*.
- Add an authorized redirect URI: `https://<your-app>.fly.dev/oauth2callback`
  (use your real Fly hostname; you can update it after `fly launch`).
- Note the **Client ID** and **Client secret**.

**2. Launch the app (first time)**
```bash
cd webui
fly launch --no-deploy            # pick a unique app name; updates fly.toml
fly volume create roach_data --size 1
```

**3. Set secrets**
```bash
fly secrets set \
  AUTH_CLIENT_ID="...apps.googleusercontent.com" \
  AUTH_CLIENT_SECRET="..." \
  AUTH_COOKIE_SECRET="$(openssl rand -hex 32)" \
  AUTH_REDIRECT_URI="https://<your-app>.fly.dev/oauth2callback" \
  ALLOWED_EMAILS="you@gmail.com,partner@gmail.com"
```

**4. Deploy**
```bash
fly deploy
```

Open the app, sign in with Google. Anyone not on `ALLOWED_EMAILS` is rejected
after authenticating.

> **Note:** the Dockerfile and `fly deploy` build from the **repo root** context
> (so the scripts/templates/config are included). Run `fly deploy` from `webui/`
> (it reads `fly.toml` there) — `flyctl` uses the git root as the build context.
> If your `flyctl` version doesn't, run from the repo root with
> `fly deploy --config webui/fly.toml --dockerfile webui/Dockerfile`.

## Persistence & concurrency

Research + drafts live on the Fly **volume** mounted at `/data`, so they survive
restarts and redeploys. The app runs as a **single instance**; saves use
optimistic locking (last-write-wins with a "changed on disk" guard) which is
sufficient for two editors. Scaling to multiple machines would need a shared
store instead of a volume — out of scope for v1.

## Environment variables

| Var | Purpose |
|-----|---------|
| `DATA_DIR` | Where `research/` + `output/` live (default: repo root; `/data` in Docker). |
| `ALLOWED_EMAILS` | Comma-separated allowlist. Empty = allow any authenticated Google user. |
| `AUTH_CLIENT_ID` / `AUTH_CLIENT_SECRET` | Google OAuth client (via Fly secrets). |
| `AUTH_COOKIE_SECRET` | Random string for the session cookie. |
| `AUTH_REDIRECT_URI` | Must match the Google client's authorized redirect URI. |
| `AUTH_DISABLED` | `1` to bypass auth — **local dev only**. |

## v2 (later): live-linting IDE

Planned evolution: a FastAPI backend exposing `core.py` (`/transform`, `/lint`,
`/drafts`) with a React + Monaco frontend that renders lint findings as inline
squiggles. No rule changes — it consumes the same seam this app does.

## v2 (later): commit uploads back to git

On a deployed instance `DATA_DIR` is the Fly volume, so research docs uploaded
here are **not** version-controlled — no history, no audit trail, which is
exactly the property RESEARCH_PROTOCOL.md leans on ("git is the system of record
for what a post was published from"). Today, closing that gap is a manual
discipline: commit deployed-UI uploads back to the repo.

The real fix is to make the seam do it: have `core.py` commit-and-push the
volume's `research/` + `output/` on save, or expose a "snapshot to git" / export
action. It lives behind `core.py`, so both this app and the v2 frontend get it
for free. Until then, treat git as the system of record by hand.
