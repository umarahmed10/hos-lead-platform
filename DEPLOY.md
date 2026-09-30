# Deploying HOS Lead Platform v2

## The one thing to understand first

This app is **not a good fit for Vercel as a single deployment**, and it's worth
30 seconds to know why before you spend time on it.

The scraper runs as a **30+ minute background thread** and keeps its state
(your leads, swept cities, pipeline progress) **on disk**. Vercel runs Python
as **serverless functions**: every request gets a fresh, stateless container
that is killed after it responds (10s on Hobby, up to 300s on Pro), with **no
persistent filesystem**. A background thread that runs for half an hour, writing
JSON state as it goes, simply cannot exist there — the function returns in
seconds and everything in memory is discarded.

So: **run the backend on a host built for long-running processes.** Three good
options below, all of which work with the included `Dockerfile`. Render is the
easiest.

---

## Recommended: Render (one blueprint, ~5 minutes)

1. Push this folder to a GitHub repo.
2. In Render: **New → Blueprint**, select the repo. It reads `render.yaml`
   and provisions a Docker web service plus a 1 GB persistent disk mounted at
   `/data` (where `leads.json` and pipeline state live).
3. In the service's **Environment** tab, set `GOOGLE_PLACES_API_KEY` to your
   key (marked `sync: false` so it stays secret). Optional — you can also just
   paste the key in the UI each time.
4. Deploy. Open the service URL. Done.

State survives restarts because it's on the mounted disk. Use the **Starter**
plan or higher — the free tier sleeps after inactivity and has less RAM than
`curl_cffi` + `lxml` are comfortable with.

---

## Railway

1. Push to GitHub. In Railway: **New Project → Deploy from GitHub repo**.
   It auto-detects the `Dockerfile`.
2. Add a **Volume**, mount path `/data`.
3. Variables: `DATA_DIR=/data`, and optionally `GOOGLE_PLACES_API_KEY=…`.
4. Deploy. Railway injects `$PORT`; the container already honors it.

## Fly.io

```bash
fly launch --no-deploy           # generates fly.toml from the Dockerfile
fly volumes create hos_data --size 1
# In fly.toml add a [mounts] section:  source = "hos_data"  destination = "/data"
fly secrets set GOOGLE_PLACES_API_KEY=your_key DATA_DIR=/data
fly deploy
```

## Local Docker (to test the image before deploying)

```bash
docker build -t hos-lead-platform .
docker run -p 5050:5050 -v "$(pwd)/data:/data" -e DATA_DIR=/data hos-lead-platform
# open http://localhost:5050
```

---

## If you specifically want Vercel in the picture

There's a legitimate split that uses Vercel for what it's genuinely good at —
serving the UI on its global edge network — while the scraper runs on a
container host:

- **Frontend on Vercel, backend on Render/Railway/Fly.**
  Deploy `static/index.html` to Vercel as a static site. Before the app's
  `<script>` runs, set the backend URL:

  ```html
  <script>window.HOS_API_BASE = "https://your-backend.onrender.com";</script>
  ```

  The UI already reads `window.HOS_API_BASE` (falls back to same-origin), and
  the backend already enables CORS, so this works without code changes. You
  get a fast, cleanly-hosted UI and a backend that can actually scrape.

What you **cannot** do is run the scraping pipeline itself on Vercel. But the
**stateless Vercel companion is now built** — see the `vercel/` folder and
`vercel/README.md`. It exposes the dashboard builder and the Google-review
checker as serverless functions with a branded UI, needs no database, and
deploys in about two minutes (`cd vercel && vercel --prod`). Run the scraper
locally or on a container host; build the deliverable and check reviews on
Vercel.

---

## Production notes

- The container runs **gunicorn with a single worker** (`--workers 1
  --threads 8`). Keep it at one worker: the pipeline is an in-process
  singleton with a background thread and on-disk state. Multiple workers would
  each hold separate, conflicting copies.
- `DATA_DIR` controls where state is written. Point it at your mounted volume.
- `GOOGLE_PLACES_API_KEY` (optional) seeds the key so cloud runs don't need it
  pasted each time; the UI field still overrides per request.
- `PORT` is read from the environment (hosts inject it); defaults to 5050.
