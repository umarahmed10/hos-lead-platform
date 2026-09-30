"""
Flooring run report — HOS-branded HTML.

Reads leads.db and writes a single self-contained HTML file. Safe to run
while the scrape is live (read-only, WAL).

    python scripts/flooring_report.py
    python scripts/flooring_report.py --out C:/path/report.html
"""

import argparse
import os
import sqlite3
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

# "wood"/"marble"/"granite"/"stone" removed — they matched countertop and
# masonry categories that are not flooring work.
FLOOR_WORDS = ("floor", "carpet", "tile", "hardwood", "vinyl", "laminate", "rug",
               "terrazzo", "linoleum", "resilient")


def q1(c, sql, default=0):
    r = c.execute(sql).fetchone()
    return (r[0] if r and r[0] is not None else default)


def build(db_path: str) -> dict:
    c = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    c.execute("PRAGMA busy_timeout=15000")
    d: dict = {}

    d["total"] = q1(c, "SELECT COUNT(*) FROM leads")
    d["with_phone"] = q1(c, "SELECT COUNT(*) FROM leads WHERE phone_normalized!=''")
    d["with_owner"] = q1(c, "SELECT COUNT(*) FROM leads WHERE owner_first!='' AND owner_first IS NOT NULL")
    # BBB serves its own bbbaihub.org / bbb.org URL as the "website" on
    # profiles that have none, so a naive non-empty count reads 100%.
    d["with_site"] = q1(c, "SELECT COUNT(*) FROM leads WHERE website IS NOT NULL "
                           "AND website!='' AND website NOT LIKE '%bbb.org%' "
                           "AND website NOT LIKE '%bbbaihub%'")
    d["states"] = q1(c, "SELECT COUNT(DISTINCT state) FROM leads WHERE state!=''")
    d["cities"] = q1(c, "SELECT COUNT(DISTINCT city) FROM leads WHERE city!=''")

    # Sweep progress: a "target" is one (city, state, term) search. Cities
    # SEARCHED is not the same as cities leads landed in — BBB returns
    # businesses near a city, so ~11 searched cities can yield 343 distinct
    # lead cities. Showing only the latter reads like far more coverage
    # than actually happened.
    done_path = os.path.join(os.path.dirname(db_path), "bbb_targets_done.txt")
    searched = set()
    n_targets = 0
    try:
        with open(done_path, encoding="utf-8") as f:
            for line in f:
                parts = line.strip().split("|")
                if len(parts) == 3:
                    n_targets += 1
                    searched.add((parts[0], parts[1]))
    except FileNotFoundError:
        pass
    d["targets_done"] = n_targets
    d["targets_total"] = len(config.TARGET_CITIES) * len(config.BBB_QUERIES)
    d["cities_searched"] = len(searched)

    d["by_city"] = c.execute(
        "SELECT city || ', ' || state, COUNT(*) n FROM leads WHERE city!='' "
        "GROUP BY 1 ORDER BY n DESC").fetchall()
    d["city_buckets"] = []
    for lo, hi, lab in [(100, 10**9, "100+"), (50, 99, "50-99"), (20, 49, "20-49"),
                        (10, 19, "10-19"), (5, 9, "5-9"), (2, 4, "2-4"), (1, 1, "1")]:
        d["city_buckets"].append(
            (lab, q1(c, f"SELECT COUNT(*) FROM (SELECT city,state,COUNT(*) n FROM leads "
                         f"WHERE city!='' GROUP BY 1,2 HAVING n BETWEEN {lo} AND {hi})")))

    d["by_state"] = c.execute(
        "SELECT state, COUNT(*) n FROM leads WHERE state!='' "
        "GROUP BY state ORDER BY n DESC").fetchall()

    cats = c.execute(
        "SELECT business_categories, COUNT(*) n FROM leads "
        "WHERE business_categories IS NOT NULL AND business_categories!='' "
        "GROUP BY 1 ORDER BY n DESC LIMIT 400").fetchall()
    # A LIKE over the whole category array counted a general contractor
    # listing "Floor Installation" among 8 categories as in-niche — that read
    # 97% and was misleading. The defensible number is whether the PRIMARY
    # (first) category is flooring. Both are reported now.
    import json as _json
    rows = c.execute("SELECT company_name, business_categories FROM leads "
                     "WHERE business_categories IS NOT NULL "
                     "AND business_categories!=''").fetchall()
    prim = anyc = named = does = 0
    for nm, cj in rows:
        try:
            lst = _json.loads(cj)
        except Exception:
            lst = [cj]
        if not lst:
            continue
        if any(w in (lst[0] or "").lower() for w in FLOOR_WORDS):
            prim += 1
        if any(w in " ".join(lst).lower() for w in FLOOR_WORDS):
            anyc += 1
        if any(w in (nm or "").lower() for w in FLOOR_WORDS):
            named += 1
        # The target definition: anyone who does flooring at all. Category
        # list OR company name. Qualification happens on the call, not here.
        if any(w in (" ".join(lst) + " " + (nm or "")).lower() for w in FLOOR_WORDS):
            does += 1
    d["cat_total"] = len(rows)
    d["in_niche"] = prim
    d["any_niche"] = anyc
    d["name_niche"] = named
    d["does_flooring"] = does
    d["top_cats"] = cats[:12]

    try:
        d["by_line"] = c.execute(
            "SELECT phone_type, COUNT(*) n FROM leads WHERE phone_type IS NOT NULL "
            "AND phone_type!='' GROUP BY 1 ORDER BY n DESC").fetchall()
    except sqlite3.OperationalError:
        d["by_line"] = []

    try:
        d["by_tier"] = c.execute(
            "SELECT tier, COUNT(*) n FROM leads WHERE tier IS NOT NULL AND tier!='' "
            "GROUP BY 1 ORDER BY 1").fetchall()
    except sqlite3.OperationalError:
        d["by_tier"] = []

    # ── Lead metadata ────────────────────────────────────────────────
    d["tiers"] = c.execute("SELECT tier, COUNT(*) n FROM leads WHERE tier!='' "
                           "GROUP BY 1 ORDER BY n DESC").fetchall()
    d["accredited"] = q1(c, "SELECT COUNT(*) FROM leads WHERE bbb_accredited IN ('1',1) "
                            "OR LOWER(bbb_accredited)='true'")
    d["rated"] = c.execute("SELECT bbb_rating, COUNT(*) n FROM leads WHERE bbb_rating!='' "
                           "GROUP BY 1 ORDER BY n DESC LIMIT 6").fetchall()
    d["yib"] = []
    for lo, hi, lab in [(0,2,"0-2 yrs"), (3,5,"3-5"), (6,10,"6-10"),
                        (11,20,"11-20"), (21,50,"21-50"), (51,200,"50+")]:
        d["yib"].append((lab, q1(c, f"SELECT COUNT(*) FROM leads WHERE "
                                    f"years_in_business BETWEEN {lo} AND {hi}")))
    d["owner"] = q1(c, "SELECT COUNT(*) FROM leads WHERE owner_first!='' AND owner_first IS NOT NULL")
    d["licensed"] = q1(c, "SELECT COUNT(*) FROM leads WHERE license_number!='' AND license_number IS NOT NULL")
    d["second_phone"] = q1(c, "SELECT COUNT(*) FROM leads WHERE secondary_phone!='' AND secondary_phone IS NOT NULL")
    d["hiring"] = q1(c, "SELECT COUNT(*) FROM leads WHERE website_has_hiring IN ('1',1) OR LOWER(website_has_hiring)='true'")
    d["financing"] = q1(c, "SELECT COUNT(*) FROM leads WHERE website_has_financing IN ('1',1) OR LOWER(website_has_financing)='true'")
    d["avg_rev"] = q1(c, "SELECT AVG(review_count_google) FROM leads WHERE review_count_google>0")
    d["avg_rating"] = q1(c, "SELECT AVG(google_rating) FROM leads WHERE google_rating>0")
    d["pct_res"] = q1(c, "SELECT AVG(pct_residential) FROM leads")
    d["call_windows"] = c.execute("SELECT call_at_ist, COUNT(*) n FROM leads "
                                  "WHERE call_at_ist!='' GROUP BY 1 ORDER BY n DESC LIMIT 6").fetchall()

    d["reviewed"] = q1(c, "SELECT COUNT(*) FROM leads WHERE review_count_google IS NOT NULL AND review_count_google>0")
    d["top_leads"] = c.execute(
        "SELECT company_name, city, state, phone_biz, "
        "COALESCE(phone_type,''), COALESCE(review_count_google,0), COALESCE(google_rating,0) "
        "FROM leads WHERE phone_normalized!='' "
        "ORDER BY COALESCE(reachability_score,0) DESC, COALESCE(review_count_google,0) DESC "
        "LIMIT 15").fetchall()
    c.close()
    return d


CSS = """
:root{--K:#111111;--W:#F3F1EC;--G2:#2A2A2A;--SL:#727272;--BZ:#8B6B3E;
--rw:rgba(243,241,236,0.06);--F0:'Cormorant Garamond',serif;
--FG:'Space Grotesk',sans-serif;--F1:'DM Sans',sans-serif;--FM:'DM Mono',monospace;}
*{box-sizing:border-box}
body{margin:0;background:var(--K);color:var(--W);font-family:var(--F1);line-height:1.65;
background-image:radial-gradient(circle at 50% -10%,rgba(139,107,62,.13) 0%,transparent 60%),
linear-gradient(rgba(243,241,236,.02) 1px,transparent 1px),
linear-gradient(90deg,rgba(243,241,236,.02) 1px,transparent 1px);
background-size:100% 100%,54px 54px,54px 54px;background-attachment:fixed;}
.wrap{max-width:1000px;margin:0 auto;padding:46px 22px 78px}
header{display:flex;align-items:center;gap:13px;margin-bottom:40px}
.mark{height:32px}.brand{font-family:var(--F0);font-size:25px}
.tag{font-family:var(--FM);font-size:9.5px;letter-spacing:.13em;text-transform:uppercase;color:var(--SL);margin-left:auto}
h1{font-family:var(--F0);font-weight:300;font-style:italic;font-size:clamp(32px,5.4vw,54px);
letter-spacing:-.01em;line-height:.95;margin:0 0 12px}
.sub{color:var(--SL);font-size:15px;max-width:62ch;margin:0 0 12px}
.stamp{font-family:var(--FM);font-size:10.5px;letter-spacing:.11em;text-transform:uppercase;color:var(--BZ);margin-bottom:38px}
h2{font-family:var(--FG);font-weight:500;font-size:20px;letter-spacing:-.015em;margin:44px 0 6px}
.lede{color:var(--SL);font-size:13.5px;margin:0 0 18px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px}
.kpi{background:rgba(22,22,22,.7);backdrop-filter:blur(20px);border:1px solid var(--rw);
border-radius:11px;padding:19px 17px}
.kpi.lead{border-top:2px solid var(--BZ)}
.kpi .n{font-family:var(--FG);font-weight:600;font-size:32px;letter-spacing:-.035em;line-height:1;display:block}
.kpi .l{font-family:var(--FM);font-size:9.5px;letter-spacing:.13em;text-transform:uppercase;color:var(--SL);margin-top:9px;display:block}
.panel{background:rgba(22,22,22,.7);backdrop-filter:blur(20px);border:1px solid var(--rw);
border-radius:11px;padding:22px;overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:13px;min-width:520px}
th{font-family:var(--FM);font-size:9.5px;letter-spacing:.13em;text-transform:uppercase;
color:var(--SL);text-align:left;padding:0 12px 11px 0;font-weight:500;white-space:nowrap}
td{padding:9px 12px 9px 0;border-top:1px solid var(--rw);vertical-align:middle}
td.num{font-family:var(--FG);font-weight:600;letter-spacing:-.02em;text-align:right}
.barrow{display:flex;align-items:center;gap:11px}
.barrow .t{min-width:104px;font-size:12.5px}
.barrow .track{flex:1;height:6px;background:rgba(243,241,236,.06);border-radius:99px;overflow:hidden}
.barrow .track i{display:block;height:100%;background:var(--BZ)}
.barrow .v{font-family:var(--FG);font-weight:600;font-size:13px;min-width:52px;text-align:right;letter-spacing:-.02em}
.pill{font-family:var(--FM);font-size:9.5px;letter-spacing:.09em;text-transform:uppercase;
padding:3px 8px;border-radius:99px;border:1px solid var(--rw);color:var(--SL)}
.pill.m{color:var(--BZ);border-color:rgba(139,107,62,.4)}
.note{border-left:2px solid var(--BZ);padding-left:15px;color:var(--SL);font-size:13.5px;margin:22px 0}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
@media(max-width:760px){.grid2{grid-template-columns:1fr}}
footer{margin-top:50px;padding-top:20px;border-top:1px solid var(--rw);color:var(--SL);font-size:12px}
"""


def bars(rows, total, limit=10):
    out = []
    mx = max((n for _, n in rows[:limit]), default=1)
    for label, n in rows[:limit]:
        pct = 100 * n / mx if mx else 0
        share = f"{100*n/total:.0f}%" if total else ""
        out.append(
            f'<div class="barrow"><span class="t">{label or "—"}</span>'
            f'<span class="track"><i style="width:{pct:.1f}%"></i></span>'
            f'<span class="v">{n:,}</span><span class="pill">{share}</span></div>')
    return "".join(out)


def render(d: dict) -> str:
    now = datetime.now().strftime("%d %b %Y · %H:%M")
    niche_pct = (100 * d["in_niche"] / d["cat_total"]) if d["cat_total"] else 0
    line_rows = d["by_line"]
    mobiles = next((n for t, n in line_rows if t == "mobile"), 0)
    line_total = sum(n for _, n in line_rows)

    lead_rows = "".join(
        f"<tr><td>{co}</td><td>{city}, {st}</td><td>{ph}</td>"
        f"<td><span class='pill{' m' if pt == 'mobile' else ''}'>{pt or '—'}</span></td>"
        f"<td class='num'>{rev:,}</td><td class='num'>{rat or '—'}</td></tr>"
        for co, city, st, ph, pt, rev, rat in d["top_leads"])

    cat_rows = "".join(
        f"<tr><td>{(cat or '—')[:52]}</td><td class='num'>{n:,}</td></tr>"
        for cat, n in d["top_cats"])

    carrier_block = (
        f'<div class="kpis">'
        + "".join(
            f'<div class="kpi{" lead" if t == "mobile" else ""}"><span class="n">{n:,}</span>'
            f'<span class="l">{t.replace("_", " ")}</span></div>' for t, n in line_rows)
        + "</div>"
        f'<div class="note"><b>{mobiles:,}</b> of {line_total:,} classified numbers are mobile '
        f'({100*mobiles/line_total:.0f}%). Mobiles reach owners; landlines reach front desks. '
        f'Dial mobile first.</div>'
    ) if line_rows else (
        '<div class="note">No numbers classified yet. Run '
        '<span style="font-family:var(--FM)">python scripts/carrier_backfill.py --limit 800</span>.</div>')

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Flooring Run Report</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,300;0,400;0,500;1,300&family=Space+Grotesk:wght@300;400;500;600;700&family=DM+Sans:wght@300;400;500&family=DM+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>{CSS}</style></head><body><div class="wrap">

<header>
  <svg class="mark" viewBox="0 0 44 56" fill="none">
    <rect x="0" y="0" width="9" height="56" fill="#F3F1EC"/>
    <rect x="35" y="0" width="9" height="56" fill="#F3F1EC"/>
    <rect x="0" y="24" width="44" height="2" fill="#8B6B3E"/></svg>
  <span class="brand">OS</span><span class="tag">Demand Infrastructure</span>
</header>

<h1>Flooring Run</h1>
<p class="sub">BBB sweep across 12 flooring and carpet search terms, 500 cities, 50 states.
Every lead stored and tagged. Filters apply at export, never at collection.</p>
<div class="stamp">Generated {now}</div>

<div class="kpis">
  <div class="kpi lead"><span class="n">{d['total']:,}</span><span class="l">Leads</span></div>
  <div class="kpi"><span class="n">{d['with_phone']:,}</span><span class="l">With phone</span></div>
  <div class="kpi"><span class="n">{d['with_owner']:,}</span><span class="l">With owner name</span></div>
  <div class="kpi"><span class="n">{d['with_site']:,}</span><span class="l">With website</span></div>
  <div class="kpi"><span class="n">{d['states']}</span><span class="l">States so far</span></div>
  <div class="kpi"><span class="n">{d['cities']:,}</span><span class="l">Cities represented</span></div>
</div>

<h2>Sweep progress</h2>
<p class="lede">A target is one search: city x term. 500 cities x 12 terms = {d['targets_total']:,}.</p>
<div class="kpis">
  <div class="kpi lead"><span class="n">{100*d['targets_done']/max(d['targets_total'],1):.0f}%</span><span class="l">Sweep complete</span></div>
  <div class="kpi"><span class="n">{d['targets_done']:,}</span><span class="l">Targets done</span></div>
  <div class="kpi"><span class="n">{d['cities_searched']}</span><span class="l">Cities searched</span></div>
  <div class="kpi"><span class="n">{d['total']//max(d['cities_searched'],1):,}</span><span class="l">Leads per city</span></div>
</div>
<div class="note"><b>Cities searched is the real progress number.</b> "Cities represented"
counts the towns leads are located in — BBB returns businesses near a searched city, so a
handful of searches spreads leads across hundreds of town names. State coverage stays
lopsided until the sweep is well through the list.</div>

<h2>Phone reachability</h2>
<p class="lede">Line type decides who picks up. Nothing is dropped — landlines are tagged, not deleted.</p>
{carrier_block}

<h2>Coverage by state</h2>
<p class="lede">Top 10 of {len(d['by_state'])} states with leads.</p>
<div class="panel">{bars(d['by_state'], d['total'])}</div>

<h2>Leads by city</h2>
<p class="lede">Top 15 of {len(d['by_city']):,} towns. Full list exported to
data/exports/leads_by_city.csv.</p>
<div class="panel">{bars(d['by_city'], d['total'], 15)}</div>

<h2>City depth</h2>
<p class="lede">How many towns hold how many leads.</p>
<div class="panel">{bars(d['city_buckets'], d['total'], 7)}</div>
<div class="note"><b>{d['city_buckets'][0][1] + d['city_buckets'][1][1] + d['city_buckets'][2][1] + d['city_buckets'][3][1]:,} towns hold 10 or more leads</b> —
that is the dense core worth routing a caller at. The long tail of one- and two-lead
towns is BBB returning businesses from the wider metro around each searched city;
they are real leads, just scattered.</div>

<h2>Target match</h2>
<p class="lede">Anyone who does flooring counts. Qualification happens on the call.</p>
<div class="kpis">
  <div class="kpi lead"><span class="n">{100*d['does_flooring']/max(d['cat_total'],1):.0f}%</span><span class="l">Does flooring</span></div>
  <div class="kpi"><span class="n">{d['does_flooring']:,}</span><span class="l">Callable</span></div>
  <div class="kpi"><span class="n">{d['cat_total']-d['does_flooring']:,}</span><span class="l">No flooring signal</span></div>
  <div class="kpi"><span class="n">{niche_pct:.0f}%</span><span class="l">Flooring-first</span></div>
</div>
<div class="note"><b>{d['does_flooring']:,} of {d['cat_total']:,} leads list flooring
somewhere</b> — in a BBB category or in the company name. That is the call list. Remodelers
and general contractors who install floors are in, deliberately.
<b>{niche_pct:.0f}%</b> are flooring-first (it is their primary category) if you want to
sort the list — but the whole set is worth dialling. The
{d['cat_total']-d['does_flooring']:,} with no flooring signal at all are concrete, roofing
and foundation firms; they are stored and tagged, and excluded from the call export.</div>

<div class="grid2" style="margin-top:20px">
  <div><h2 style="margin-top:0">Top categories</h2>
    <div class="panel"><table><tr><th>BBB category</th><th style="text-align:right">Leads</th></tr>
    {cat_rows}</table></div></div>
  <div><h2 style="margin-top:0">Run shape</h2>
    <div class="panel"><table>
      <tr><td>Search terms</td><td class="num">12</td></tr>
      <tr><td>Target cities</td><td class="num">500</td></tr>
      <tr><td>City × term targets</td><td class="num">6,000</td></tr>
      <tr><td>Leads per city</td><td class="num">{d['total']//max(d['cities'],1)}</td></tr>
      <tr><td>Phone coverage</td><td class="num">{100*d['with_phone']/max(d['total'],1):.0f}%</td></tr>
      <tr><td>Website coverage</td><td class="num">{100*d['with_site']/max(d['total'],1):.0f}%</td></tr>
    </table></div></div>
</div>

<h2>Lead metadata</h2>
<p class="lede">What is actually populated on each record, across all {d['total']:,} leads.</p>
<div class="kpis">
  <div class="kpi lead"><span class="n">{d['owner']:,}</span><span class="l">Owner named</span></div>
  <div class="kpi"><span class="n">{d['accredited']:,}</span><span class="l">BBB accredited</span></div>
  <div class="kpi"><span class="n">{d['licensed']:,}</span><span class="l">License on file</span></div>
  <div class="kpi"><span class="n">{d['second_phone']:,}</span><span class="l">2nd phone</span></div>
  <div class="kpi"><span class="n">{d['hiring']:,}</span><span class="l">Hiring now</span></div>
  <div class="kpi"><span class="n">{d['financing']:,}</span><span class="l">Offers financing</span></div>
</div>

<div class="grid2" style="margin-top:18px">
  <div><h2 style="margin-top:0">Tier</h2>
    <div class="panel">{bars(d['tiers'], d['total'], 4)}</div>
    <div class="note">Tier is the platform's own reachability + intent score.
    A is the call-first band.</div></div>
  <div><h2 style="margin-top:0">Years in business</h2>
    <div class="panel">{bars(d['yib'], d['total'], 6)}</div></div>
</div>

<div class="grid2" style="margin-top:18px">
  <div><h2 style="margin-top:0">BBB rating</h2>
    <div class="panel">{bars(d['rated'], d['total'], 6)}</div></div>
  <div><h2 style="margin-top:0">Best call window (IST)</h2>
    <div class="panel">{bars(d['call_windows'], d['total'], 6)}</div>
    <div class="note">Derived from each lead's US time zone — the IST hour that
    equals 7am local.</div></div>
</div>

<div class="kpis" style="margin-top:18px">
  <div class="kpi"><span class="n">{d['avg_rev']:.0f}</span><span class="l">Avg Google reviews</span></div>
  <div class="kpi"><span class="n">{d['avg_rating']:.2f}</span><span class="l">Avg rating</span></div>
  <div class="kpi"><span class="n">{d['pct_res']:.0f}%</span><span class="l">Residential mix</span></div>
  <div class="kpi"><span class="n">{d['reviewed']:,}</span><span class="l">Have review data</span></div>
</div>

<h2>Call first</h2>
<p class="lede">Highest reachability score, phone present.</p>
<div class="panel"><table>
<tr><th>Company</th><th>Location</th><th>Phone</th><th>Line</th><th style="text-align:right">Reviews</th><th style="text-align:right">Rating</th></tr>
{lead_rows}</table></div>

<footer>HOS Automations · Flooring run · Generated from leads.db · Calls. Jobs. Growth.</footer>
</div></body></html>"""


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=config.DB_PATH)
    ap.add_argument("--out", default="data/exports/flooring_report.html")
    a = ap.parse_args()
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    html = render(build(a.db))
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Report written: {a.out}  ({len(html):,} bytes)")
