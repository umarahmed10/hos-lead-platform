# HOS Cloud Companion — Vercel

This is the **Vercel-deployable half** of the platform. It does the two things
that fit serverless cleanly — **building cold-calling dashboards** and
**checking Google reviews** — as stateless request/response functions. No
database, no disk, no background threads.

The BBB scraper is *not* here, and that's deliberate: it runs a 30+ minute
background sweep and holds state on disk, which serverless can't do. The
scraper lives in the parent folder and runs locally or on a container host
(see `../DEPLOY.md`). This companion takes the leads it produces and turns
them into the deliverable, from anywhere, with nothing to install.

## What's in here

```
vercel/
├── api/
│   ├── build_dashboard.py   POST leads JSON → full Cold Calling Dashboard (xlsx)
│   ├── check_reviews.py     POST businesses → Google review counts (batched)
│   ├── validate_key.py      POST api_key → is it valid?
│   └── _lib/                shared logic, reused from the main app
│       (dashboard_builder, gmaps_reviewer, tz_resolver, city_coords_seed)
├── index.html               branded single-page UI for both tools
├── requirements.txt         openpyxl + tzdata (that's it)
└── vercel.json              function config (maxDuration)
```

## Deploy (2 minutes)

1. Install the CLI once: `npm i -g vercel`
2. From this `vercel/` folder: `vercel` (first run links/creates the project),
   then `vercel --prod` to ship.
   - Or: push the repo to GitHub and import it in the Vercel dashboard,
     setting the **Root Directory** to `vercel`.
3. (Optional) In Project → Settings → Environment Variables, add
   `GOOGLE_PLACES_API_KEY`. If set, the review checker uses it as a fallback
   so you don't have to paste the key in the UI. The UI field always wins.

That's the whole thing. Open the deployment URL and you've got the dashboard
builder and review checker running on Vercel.

## How it stays inside serverless limits

- **Dashboard build** is a single request: leads in, xlsx out (base64). Bodies
  stay well under Vercel's 4.5 MB request limit for typical lead sets.
- **Review checking** is the only part that makes many slow external calls, so
  the function processes a **capped batch** (≤12) per request. The UI chunks
  your full list into batches of 8 and shows progress — so a 500-business list
  is 60-odd quick calls, never one long one that would time out.

## Notes

- `tzdata` is in requirements so the Call At (IST) column computes correctly on
  Vercel's runtime (which may not ship a system tz database).
- CORS is open on the functions, so you can also point the main app's UI at
  this deployment if you ever want to split them.
- This is additive. Nothing here changes how the local/container app works.
