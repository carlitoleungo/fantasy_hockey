# Running Locally

## First-time setup (new machine)

### 1. Python environment

The codebase uses Python 3.10+ syntax (`str | None`). macOS ships Python 3.9, so you need a newer version. Use `uv`:

```bash
uv python install 3.12
uv venv .venv --python 3.12
source .venv/bin/activate
uv pip install -r requirements-dev.txt   # locked app deps + pytest
```

The `.venv` directory is local to this project and won't affect other projects.

### 2. Environment variables

Create a `.env` file in the project root (gitignored):

```bash
YAHOO_CLIENT_ID=your_client_id_here
YAHOO_CLIENT_SECRET=your_client_secret_here
YAHOO_REDIRECT_URI=https://your-ngrok-subdomain.ngrok-free.dev/auth/callback
```

Get your `client_id` and `client_secret` from the Yahoo Developer Console.

### 3. ngrok (HTTPS tunnel)

Yahoo OAuth requires an HTTPS redirect URI. ngrok provides this for local development.

Install: https://ngrok.com/download (or `brew install ngrok`)

Start a tunnel:
```bash
ngrok http 8000
```

ngrok gives you a stable subdomain on the free plan (e.g. `https://blatancy-grill-garage.ngrok-free.dev`). Add `https://your-subdomain.ngrok-free.dev/auth/callback` as a redirect URI in the Yahoo Developer Console, and set it as `YAHOO_REDIRECT_URI` in your `.env`.

**Access the app via the ngrok URL**, not `localhost:8000` — OAuth callbacks must land on the registered HTTPS host.

---

### 4. Styles (only when you change templates or CSS)

The built stylesheet `web/static/app.css` is committed, so running the app needs no Node. After
adding Tailwind classes to a template or editing `web/styles/app.css`, rebuild it (Node 18+):

```bash
cd web/styles && npm install && npm run build   # or `npm run watch` while editing
```

`npm run fonts` re-copies the self-hosted fonts into `web/static/fonts/` (only needed when
changing font weights or versions).

## Subsequent runs

```bash
# Terminal 1 — activate venv and start the server
source .venv/bin/activate
python -m uvicorn web.main:app --reload

# Terminal 2 — start the HTTPS tunnel
ngrok http 8000
```

Then open `https://your-ngrok-subdomain.ngrok-free.dev` in your browser.

## Deploying (Vercel + Supabase)

Production runs on Vercel with a Supabase Postgres database, at hockey.carlinleung.com.
Vercel deploys `main` on every push; pull requests get preview deployments. Why this setup:
docs/DECISIONS.md, 2026-12-05.

### One-time setup

1. **Supabase.** New project, region **East US (North Virginia)** to sit next to Vercel's
   `iad1`. The app logs in as its own role, not `postgres`, so it owns only its own tables.
   In the SQL editor:
   `CREATE ROLE hockey_app LOGIN PASSWORD '<random>' NOINHERIT; GRANT USAGE, CREATE ON SCHEMA public TO hockey_app;`
   `DATABASE_URL` is then
   `postgresql://hockey_app.<project-ref>:<password>@<pooler-host>:6543/postgres?sslmode=require`.
   Take `<pooler-host>` from *Connect* → *Transaction pooler*; it differs between projects
   (`aws-2-us-east-1.pooler.supabase.com` for the current one). The app creates its tables on
   first start.
2. **Vercel.** *Add New… → Project*, import `carlitoleungo/fantasy_hockey`. Vercel reads
   `pyproject.toml` (FastAPI entrypoint `web.main:app`) and `vercel.json`; no build settings
   to change. Under *Settings → Environment Variables* add, for Production:
   - `DATABASE_URL` = the pooler URL from step 1
   - `YAHOO_CLIENT_ID`, `YAHOO_CLIENT_SECRET` = from your local `.env`
   - `YAHOO_REDIRECT_URI` = `https://hockey.carlinleung.com/auth/callback`
   - `HTTPS_ONLY` = `true`
   - `VERCEL_SUPPORT_LARGE_FUNCTIONS` = `1` (the app is ~285 MB with pandas and pyarrow,
     over the standard function size; new projects usually have this on already)
   Then redeploy so the variables take effect.
3. **Domain.** In the Vercel project, *Settings → Domains → Add* `hockey.carlinleung.com`.
   carlinleung.com's DNS is on **Cloudflare**, so add a record there: type `CNAME`, name
   `hockey`, target `cname.vercel-dns.com`, proxy status **DNS only** (grey cloud). HTTPS is
   then issued by Vercel automatically.
4. **Yahoo.** In the Yahoo developer console, set the app's redirect URI to
   `https://hockey.carlinleung.com/auth/callback`. If it allows only one, make a second
   Yahoo app for local (ngrok) use and keep its keys in your local `.env`.
5. Open `/health`, `/demo/overview`, then sign in.

### Current setup (2026-12-05)

Vercel project `fantasy-hockey` (team "Carlin's projects"), Supabase project "Fantasy Hockey"
(`pjdrbetwypwreiabpzge`, us-east-1), app role `hockey_app`.

### Off-season

Supabase pauses free projects after 7 days without activity. The app then can't sign anyone
in; restore the project from the Supabase dashboard (one click) and it carries on with its data.

### Running against Postgres locally (optional)

Set `DATABASE_URL` in `.env` to any Postgres (a local one, or a Supabase branch) to run the
production storage path. The Postgres tests need a scratch database they may wipe:

```bash
TEST_DATABASE_URL=postgresql://postgres@localhost:5432/postgres .venv/bin/python -m pytest tests/test_hosted_storage.py
```
