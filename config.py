"""
HOS Scraper Master — master config.

All tunable knobs live here: worker pool sizes, delays, source list,
DB/log paths. Per-source scraping logic (queries, selectors, blocklists)
lives with each agent in agents/ — this file only holds cross-cutting
settings that scheduler.py and core/ need at import time.
"""

import os

# Load .env if present (python-dotenv). Keeps secrets like IPQS_API_KEY out of
# source. No-op if the package or file is missing.
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

# ── Paths ────────────────────────────────────────────────────────────────
DATA_DIR = os.environ.get("DATA_DIR", "data")
DB_PATH = os.path.join(DATA_DIR, "leads.db")
PIPELINE_STATE_PATH = os.path.join(DATA_DIR, "pipeline_state.json")
NPA_TIMEZONE_PATH = os.path.join(DATA_DIR, "npa_timezone.json")
LOG_DIR = "logs"
LOG_PATH = os.path.join(LOG_DIR, "scraper.log")

# ── Server ───────────────────────────────────────────────────────────────
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "5050"))

# ── Carrier-type lookup API keys (Tier 0 cell confirmation) ─────────────
ABSTRACT_API_KEY = "443726fa0dc044c2bd4b1079511f467a"
VERIPHONE_KEY = "5DF5F707F6B94BEFA19DBDE5C4CC6387"
OMKAR_API_KEY = "ok_1514fcae6cadbe32e4e1611370036bf9"

# ── Google Places review enrichment (Places API New, searchText) ────────
GOOGLE_PLACES_KEY = os.environ.get("GOOGLE_PLACES_KEY", "") or os.environ.get("GOOGLE_PLACES_API_KEY", "") or "AIzaSyCgG-qzvzAwSLNztkJPtLpQXfyyPsu6qWg"
PLACES_API_DELAY = 0.15

# Phase 8 (2026-06-28) — Google Places quota safety.
# A full ~75k-lead scrape would burn the daily free quota in minutes, so every
# Places call is gated by a per-calendar-day counter persisted to disk.
ENABLE_GMAPS_FILL_COLLECTION = False   # OFF — Google Places NOT used as a collection source
ENABLE_GMAPS_REVIEW_ENRICHMENT = True  # ON — review/rating lookup during enrichment
GMAPS_DAILY_QUERY_LIMIT = 5000         # hard cap per calendar day (bumped for Tier-A review backfill)
GMAPS_QUOTA_PATH = "data/gmaps_quota.json"

# ── Worker pool sizes (per source, concurrent requests) ─────────────────
# Phase 0 purge removed the blocked/dead scraper agents (yelp, yp, manta,
# angi, hotfrog, thumbtack). State-license worker entries are added per
# state in Phase 2.
WORKERS = {
    "bbb": 15,            # Cloudflare blocks BBB at high concurrency
    "enrichment": 10,     # website-intel + Google Places workers
    "state_license_FL": 2,  # single bulk CSV download — low concurrency
    "state_license_NC": 2,  # form sweep; detail fan-out is internal (DETAIL_WORKERS)
}

# ── Sources enabled this run ─────────────────────────────────────────────
# Phase 0: only BBB survived the purge. Phase 2 adds state-license agents as
# each is built and verified live. FL = DBPR weekly CSV extract (verified).
ENABLED_SOURCES = ["bbb"]  # flooring run: FL/NC license agents are plumbing/HVAC-only

# ── BBB agent ──────────────────────────────────────────────────────────────
# 500 cities × 4 queries = 2,000 (city, state, query) targets per full sweep.
BBB_QUERIES = [
    "Floor Waxing",
    "floor hardwood",
    "Floor Refinishing",
    "floor restoration",
    "Floor Coverings",
    "Rubber Flooring",
    "custom flooring",
    "Vinyl Flooring",
    "Flooring Contractors",
    "flooring hardwood",
    "carpet installation",
    "carpet flooring",
]
# Flooring niche, 2026-08-24. Terms run SEPARATELY, not as one phrase.
# Measured live (Atlanta/Dallas/Cleveland, % of returned profiles whose BBB
# category is actually flooring-related):
#   carpet installation 23-50% | Floor Refinishing 35-45% | Floor Coverings 29%
#   floor restoration/custom flooring 20% | carpet flooring 18%
#   Flooring Contractors 13-21% | flooring hardwood 13% | Vinyl Flooring 6%
#   Floor Waxing 21% (mostly commercial-cleaning) | Rubber Flooring 0-3% (dud)
# The combined phrase blob scores 83% precision in Atlanta but returns only
# ONE result in Dallas and Cleveland — precision with no volume. Rejected.
# Flooring/carpet niche, set 2026-08-24. All six verified live against BBB
# (Atlanta, GA): 12-17 profile links on page 1 each. 500 cities x 6 queries
# = 3,000 (city, state, query) targets per full sweep.
MAX_SEARCH_PAGES = 20
EMPTY_PAGE_STREAK_LIMIT = 2
RESULTS_PER_PAGE = 15
MAX_RETRIES_PER_URL = 2
REQUEST_DELAY_MIN = 0.8
REQUEST_DELAY_MAX = 1.8
CONNECT_TIMEOUT = 8
READ_TIMEOUT = 15

# ── Persistence / resume safety ───────────────────────────────────────────
PERSIST_BATCH = 50  # max leads of progress lost on a hard crash (by design)

# ── Scoring thresholds (mirrors CLAUDE.md Scoring Models) ────────────────
# Recalibrated 2026-06-24: the original thresholds assumed enrichment
# signals (cell confirmation, license match) would already be present.
# Phase 5 (2026-06-28) rebuilt scoring around what Phases 1-4 actually populate
# (BBB accreditation, license #, owner identity, years in business), so a clean
# BBB+license lead now clears 45+ reachability without cell enrichment. Tiers:
#   A = strong reachability AND a buying signal -> call today
#   B = decent reachability OR a strong signal  -> call this week
#   C = DISABLED (floor 9999) — Yashas only works A and B; everything else skips
# Signal floors lowered for the cold-call use case (2026-06-28): reachability
# (owner picks up) is the binding constraint, not signal (shows buying intent) —
# the rep is dialing them regardless and the pitch carries the rest. A stricter
# "warm-only" tier above A could sit on signal>=25 later if higher-touch
# outreach is ever wanted; not built now.
TIER_A_REACHABILITY_MIN = 45
TIER_A_SIGNAL_MIN = 15          # was 25
TIER_B_REACHABILITY_MIN = 22
TIER_B_SIGNAL_MIN = 10          # was 20
TIER_C_REACHABILITY_MIN = 9999  # Tier C effectively disabled

# ── Google Sheets export ─────────────────────────────────────────────────
SHEETS_FIXED_COLUMNS = 21  # COL 1-21 must never change order (Apps Script)
GOOGLE_SHEETS_CREDS_PATH = os.environ.get("GOOGLE_SHEETS_CREDS_PATH", "") or "data/sheets_service_account.json"
GOOGLE_SHEETS_SPREADSHEET_ID = os.environ.get("GOOGLE_SHEETS_SPREADSHEET_ID", "") or "1OTpYq4flk7nMfwoAaoDUhDQNSdnTgqFrIoWIXLtxvGs"

# ── Enrichment toggles ───────────────────────────────────────────────────
# Intent detection launches a headless browser; leaving it on during a bulk
# scrape spawned one Chromium per lead and buried throughput. Off by default —
# run it as a separate gated pass over Tier-A/B leads if/when wanted.
ENABLE_INTENT_DETECTION = False

# Alt-phone discovery (DuckDuckGo local + deep website phone scrape) finds
# *candidate* numbers it can't prove are mobile, so they're only logged for
# review — not worth the per-lead latency during a bulk sweep. Off by default.
ENABLE_ALT_PHONE_LOOKUP = False

# Hard ceiling (seconds) on a single lead's full enrichment pass. Protects
# the bounded enrichment pool from any one stuck network call.
ENRICH_TIMEOUT = 40

# ── LLM fallback (last resort only, free tier) ───────────────────────────
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
GROQ_MODEL = "llama-3.3-70b-versatile"

# ── Phase 5: phone-type verification (IPQS line-lookup) ──────────────────
# Free tier ~5,000 lookups/month. Key comes from .env (IPQS_API_KEY) — never
# hardcode. Calibration run only; not wired into export filtering yet.
IPQS_API_KEY = os.environ.get("IPQS_API_KEY", "")
IPQS_REQUEST_DELAY = float(os.environ.get("IPQS_REQUEST_DELAY", "0.1"))  # ~10 req/s
IPQS_PHONE_VERIFY_DIR = os.path.join(DATA_DIR, "phone_verify_runs")

# ── BBB target cities ─────────────────────────────────────
# 500 (city, state) pairs Yashas hand-built from BBB's national list.
# Migrated verbatim from config_v2_legacy.py in Phase 1a — do NOT filter,
# dedupe, sort, or "clean" this list.
TARGET_CITIES = [
    # 500 cities across 50 states (expanded from BBB national list)
    # FL
    ("Hollywood", "FL"), ("Melbourne", "FL"), ("Naples", "FL"), ("Tallahassee", "FL"),
    ("Lakeland", "FL"), ("Sarasota", "FL"), ("Doral", "FL"), ("Alafaya", "FL"),
    ("Sweetwater", "FL"), ("Zephyrhills", "FL"),
    # IL
    ("Aurora", "IL"), ("Joliet", "IL"), ("Naperville", "IL"), ("Volo", "IL"),
    ("Belleville", "IL"), ("Kildeer", "IL"), ("Elgin", "IL"), ("Shorewood", "IL"),
    ("Cragin", "IL"), ("Champaign", "IL"),
    # PA
    ("Pittsburgh", "PA"), ("Reading", "PA"), ("York", "PA"), ("Erie", "PA"),
    ("Lancaster", "PA"), ("Scranton", "PA"), ("Easton", "PA"), ("Chester", "PA"),
    ("Levittown", "PA"), ("Collegeville", "PA"),
    # AZ
    ("Tucson", "AZ"), ("Mesa", "AZ"), ("Scottsdale", "AZ"), ("Glendale", "AZ"),
    ("Tempe", "AZ"), ("Peoria", "AZ"), ("Flagstaff", "AZ"), ("Coronado", "AZ"),
    ("Buckeye", "AZ"), ("Guadalupe", "AZ"),
    # NV
    ("Reno", "NV"), ("Sparks", "NV"), ("Bordertown", "NV"), ("Somersett", "NV"),
    ("Lawton", "NV"), ("Lakeview", "NV"), ("Steamboat", "NV"), ("Mustang", "NV"),
    ("Patrick", "NV"), ("Peterson", "NV"),
    # CO
    ("Littleton", "CO"), ("Pueblo", "CO"), ("Englewood", "CO"), ("Golden", "CO"),
    ("Brighton", "CO"), ("Evans", "CO"), ("Frederick", "CO"), ("Timnath", "CO"),
    ("Hermosa", "CO"), ("Purgatory", "CO"),
    # TN
    ("Bartlett", "TN"), ("Antioch", "TN"), ("Cordova", "TN"), ("Lebanon", "TN"),
    ("Columbia", "TN"), ("Brentwood", "TN"), ("Rudderville", "TN"), ("Collierville", "TN"),
    ("Fisherville", "TN"), ("Baileyton", "TN"),
    # NC
    ("Cary", "NC"), ("Waughtown", "NC"), ("Monroe", "NC"), ("Hickory", "NC"),
    ("Apex", "NC"), ("Vandalia", "NC"), ("Caldwell", "NC"), ("Bridgewater", "NC"),
    ("Burkemont", "NC"), ("Enola", "NC"),
    # GA
    ("Atlanta", "GA"), ("Columbus", "GA"), ("Alpharetta", "GA"), ("Cumming", "GA"),
    ("Gainesville", "GA"), ("Douglasville", "GA"), ("Lithonia", "GA"), ("McDonough", "GA"),
    ("Dunwoody", "GA"), ("Porterdale", "GA"),
    # VA
    ("Richmond", "VA"), ("Norfolk", "VA"), ("Arlington", "VA"), ("Fairfax", "VA"),
    ("Henrico", "VA"), ("Hampton", "VA"), ("Lynchburg", "VA"), ("Midlothian", "VA"),
    ("Winchester", "VA"), ("Annandale", "VA"),
    # MD
    ("Southern MD Facility", "MD"), ("Frederick", "MD"), ("Bethesda", "MD"), ("Columbia", "MD"),
    ("Hagerstown", "MD"), ("Germantown", "MD"), ("Glenarden", "MD"), ("Ellicott", "MD"),
    ("Pikesville", "MD"), ("Cheverly", "MD"),
    # OK
    ("Norman", "OK"), ("Lawton", "OK"), ("Moore", "OK"), ("Yukon", "OK"),
    ("Stillwater", "OK"), ("Enid", "OK"), ("Clairemore", "OK"), ("Shawnee", "OK"),
    ("Bartlesville", "OK"), ("Sapulpa", "OK"),
    # AL
    ("Rehobeth", "AL"), ("Gadsden", "AL"), ("Madison", "AL"), ("Decatur", "AL"),
    ("Taylor", "AL"), ("Daphne", "AL"), ("Northport", "AL"), ("Prichard", "AL"),
    ("Hodgesville", "AL"), ("Albertville", "AL"),
    # SC
    ("Columbia", "SC"), ("Summerville", "SC"), ("Sumter", "SC"), ("Bluffton", "SC"),
    ("Barr", "SC"), ("Greenwood", "SC"), ("Taylors", "SC"), ("Brogdon", "SC"),
    ("Frens", "SC"), ("Greenview", "SC"),
    # MI
    ("Mi Metro", "MI"), ("Detroit", "MI"), ("Brownstown", "MI"), ("Kentwood", "MI"),
    ("Canton", "MI"), ("Macomb", "MI"), ("Westland", "MI"), ("Waterford", "MI"),
    ("Cutlerville", "MI"), ("Midland", "MI"),
    # OH
    ("Cleveland", "OH"), ("Toledo", "OH"), ("Akron", "OH"), ("Mansfield", "OH"),
    ("Montgomery", "OH"), ("Pataskala", "OH"), ("Newark", "OH"), ("Dublin", "OH"),
    ("Ridgeville", "OH"), ("Chatham", "OH"),
    # AK
    ("Anchorage", "AK"), ("Wasilla", "AK"), ("Palmer", "AK"), ("Ketchikan", "AK"),
    ("Kasaan", "AK"), ("Akhiok", "AK"), ("Chiniak", "AK"), ("Homer", "AK"),
    ("Napaskiak", "AK"), ("Newtok", "AK"),
    # AR
    ("Bryant", "AR"), ("Paragould", "AR"), ("Gleason", "AR"), ("Saltillo", "AR"),
    ("Skunkhollow", "AR"), ("Lakeside", "AR"), ("Haskell", "AR"), ("Salesville", "AR"),
    ("Blytheville", "AR"), ("Wheeler", "AR"),
    # CA
    ("Ontario", "CA"), ("Corona", "CA"), ("Hayward", "CA"), ("Fremont", "CA"),
    ("Oceanside", "CA"), ("Montclair", "CA"), ("Escondido", "CA"), ("Torrance", "CA"),
    ("Richmond", "CA"), ("Northridge", "CA"),
    # CT
    ("Bridgeport", "CT"), ("Danbury", "CT"), ("Fairfield", "CT"), ("Milford", "CT"),
    ("Hazardville", "CT"), ("Huntington", "CT"), ("Shelton", "CT"), ("Greenwich", "CT"),
    ("Norwichtown", "CT"), ("Trumbull", "CT"),
    # DE
    ("Wilmington", "DE"), ("Elsmere", "DE"), ("Edgemoor", "DE"), ("Marshallton", "DE"),
    ("Leipsic", "DE"), ("Smyrna", "DE"), ("Blades", "DE"), ("Hockessin", "DE"),
    ("Camden", "DE"), ("Wyoming", "DE"),
    # HI
    ("Kaneohe", "HI"), ("Hilo", "HI"), ("Makakilo", "HI"), ("Aiea", "HI"),
    ("Kahului", "HI"), ("Lihue", "HI"), ("Pahoa", "HI"), ("Waimanalo", "HI"),
    ("Kula", "HI"), ("Kalaheo", "HI"),
    # ID
    ("Boise", "ID"), ("Bowmont", "ID"), ("Grant", "ID"), ("Tyhee", "ID"),
    ("Burton", "ID"), ("Plano", "ID"), ("Sunnydell", "ID"), ("Thornton", "ID"),
    ("Lewiston", "ID"), ("Groveland", "ID"),
    # IN
    ("Indianapolis", "IN"), ("Southport", "IN"), ("Hammond", "IN"), ("Fishers", "IN"),
    ("Darmstadt", "IN"), ("Greenwood", "IN"), ("Valparaiso", "IN"), ("Oaklandon", "IN"),
    ("Goshen", "IN"), ("Homecroft", "IN"),
    # IA
    ("Davenport", "IA"), ("Dubuque", "IA"), ("Ames", "IA"), ("Ankeny", "IA"),
    ("Julien", "IA"), ("Shueyville", "IA"), ("Risingsun", "IA"), ("Bettendorf", "IA"),
    ("Riverdale", "IA"), ("Clive", "IA"),
    # KS
    ("Lenexa", "KS"), ("Eastborough", "KS"), ("Leawood", "KS"), ("Leavenworth", "KS"),
    ("Edgerton", "KS"), ("Capaldo", "KS"), ("Medora", "KS"), ("Antonino", "KS"),
    ("Gardner", "KS"), ("Centropolis", "KS"),
    # KY
    ("Louisville", "KY"), ("Owensboro", "KY"), ("Okolona", "KY"), ("Richardsville", "KY"),
    ("Paducah", "KY"), ("Elizabethtown", "KY"), ("Georgetown", "KY"), ("Somerset", "KY"),
    ("Shively", "KY"), ("Summitt", "KY"),
    # LA
    ("La Place", "LA"), ("La Chute", "LA"), ("Pointe A La Hache", "LA"), ("Metairie", "LA"),
    ("Slidell", "LA"), ("Alex", "LA"), ("Covington", "LA"), ("Cheniere", "LA"),
    ("Hammond", "LA"), ("Pineville", "LA"),
    # ME
    ("Hermon", "ME"), ("Benton", "ME"), ("Winslow", "ME"), ("Augusta", "ME"),
    ("Dayton", "ME"), ("Auburn", "ME"), ("Scarborough", "ME"), ("Westbrook", "ME"),
    ("Windham", "ME"), ("Amherst", "ME"),
    # MA
    ("Framingham", "MA"), ("Waltham", "MA"), ("Beachmont", "MA"), ("Revere", "MA"),
    ("Taunton", "MA"), ("Methuen", "MA"), ("Arlington", "MA"), ("Montgomery", "MA"),
    ("Everett", "MA"), ("Leominster", "MA"),
    # MN
    ("Minneapolis", "MN"), ("Edina", "MN"), ("Otsego", "MN"), ("Nowthen", "MN"),
    ("Plymouth", "MN"), ("Eagan", "MN"), ("Osseo", "MN"), ("Roseville", "MN"),
    ("Corcoran", "MN"), ("Argonne", "MN"),
    # MS
    ("Gulfport", "MS"), ("Byram", "MS"), ("Southaven", "MS"), ("Carterville", "MS"),
    ("Dixie", "MS"), ("Maybank", "MS"), ("Morriston", "MS"), ("Runnelstown", "MS"),
    ("Blackjack", "MS"), ("Muldrow", "MS"),
    # MO
    ("Springfield", "MO"), ("Wildwood", "MO"), ("Independence", "MO"), ("Dardenne", "MO"),
    ("Raytown", "MO"), ("Chesterfield", "MO"), ("Sherman", "MO"), ("Easley", "MO"),
    ("Huntsdale", "MO"), ("Hazelwood", "MO"),
    # MT
    ("Helena", "MT"), ("Creston", "MT"), ("Evergreen", "MT"), ("Walkerville", "MT"),
    ("Stevensville", "MT"), ("Heath", "MT"), ("Anaconda", "MT"), ("Fairmont", "MT"),
    ("Dillon", "MT"), ("Hardin", "MT"),
    # NE
    ("Lincoln", "NE"), ("Ingleside", "NE"), ("Elkhorn", "NE"), ("Scottsbluff", "NE"),
    ("Florence", "NE"), ("Bethany", "NE"), ("Rockford", "NE"), ("Plattsmouth", "NE"),
    ("Blair", "NE"), ("Terrytown", "NE"),
    # NH
    ("Londonderry", "NH"), ("Concord", "NH"), ("Salem", "NH"), ("Unity", "NH"),
    ("Surry", "NH"), ("Newington", "NH"), ("Portsmouth", "NH"), ("Bedford", "NH"),
    ("Brentwood", "NH"), ("Exeter", "NH"),
    # NJ
    ("Newark", "NJ"), ("Trenton", "NJ"), ("Lakewood", "NJ"), ("Clifton", "NJ"),
    ("Dundee", "NJ"), ("Bayonne", "NJ"), ("Guttenberg", "NJ"), ("Monitor", "NJ"),
    ("Taurus", "NJ"), ("Jerseyville", "NJ"),
    # NM
    ("Albuquerque", "NM"), ("Farmington", "NM"), ("Hobbs", "NM"), ("Alamogordo", "NM"),
    ("Chaparral", "NM"), ("Nambe", "NM"), ("Elkins", "NM"), ("Sunshine", "NM"),
    ("Pueblitos", "NM"), ("Romeroville", "NM"),
    # NY
    ("Flushing", "NY"), ("Buffalo", "NY"), ("Yonkers", "NY"), ("Syracuse", "NY"),
    ("Astoria", "NY"), ("Cheektowaga", "NY"), ("Corona", "NY"), ("Greece", "NY"),
    ("Glendale", "NY"), ("Pendleton", "NY"),
    # ND
    ("Bismarck", "ND"), ("Minot", "ND"), ("Ruthville", "ND"), ("Lincoln", "ND"),
    ("Buford", "ND"), ("Huff", "ND"), ("Mandan", "ND"), ("Jamestown", "ND"),
    ("Eldridge", "ND"), ("Homer", "ND"),
    # OR
    ("Eugene", "OR"), ("Beaverton", "OR"), ("Hillsboro", "OR"), ("Aloha", "OR"),
    ("Damascus", "OR"), ("Parkrose", "OR"), ("Redland", "OR"), ("Helvetia", "OR"),
    ("Roseburg", "OR"), ("Hugo", "OR"),
    # RI
    ("Bristol", "RI"), ("Matunuck", "RI"), ("Centerdale", "RI"), ("Esmond", "RI"),
    ("Warren", "RI"), ("Burrillville", "RI"), ("Rumford", "RI"), ("Kingston", "RI"),
    ("Pascoag", "RI"), ("Exeter", "RI"),
    # SD
    ("Rockerville", "SD"), ("Hisega", "SD"), ("Ordway", "SD"), ("Kampeska", "SD"),
    ("Rauville", "SD"), ("Betts", "SD"), ("Fairbank", "SD"), ("Francis", "SD"),
    ("Pierre", "SD"), ("Rousseau", "SD"),
    # TX
    ("Humble", "TX"), ("Brownsville", "TX"), ("Fulshear", "TX"), ("Mission", "TX"),
    ("Palmhurst", "TX"), ("Odessa", "TX"), ("Denton", "TX"), ("Pasadena", "TX"),
    ("Beaumont", "TX"), ("Keller", "TX"),
    # UT
    ("Ogden", "UT"), ("Murray", "UT"), ("Orem", "UT"), ("Uintah", "UT"),
    ("Arsenal", "UT"), ("Daybreak", "UT"), ("Marriott", "UT"), ("Slaterville", "UT"),
    ("Warren", "UT"), ("Crescent", "UT"),
    # VT
    ("Georgia", "VT"), ("Berlin", "VT"), ("Brookside", "VT"), ("Pinewood", "VT"),
    ("Clementwood", "VT"), ("Rutland", "VT"), ("Colchester", "VT"), ("Barre", "VT"),
    ("Brattleboro", "VT"), ("Dummerston", "VT"),
    # WA
    ("Tacoma", "WA"), ("Spokane", "WA"), ("Bothell", "WA"), ("Puyallup", "WA"),
    ("Seatac", "WA"), ("Pasco", "WA"), ("Lakewood", "WA"), ("Kirkland", "WA"),
    ("Issaquah", "WA"), ("Wenatchee", "WA"),
    # WV
    ("Mozart", "WV"), ("Warwood", "WV"), ("Bellview", "WV"), ("Fairmont", "WV"),
    ("Jordan", "WV"), ("Monongah", "WV"), ("Princeton", "WV"), ("Clarksburg", "WV"),
    ("Stonewood", "WV"), ("Weirton", "WV"),
    # WI
    ("Kenosha", "WI"), ("Appleton", "WI"), ("Wawatosa", "WI"), ("Vernon", "WI"),
    ("Brookfield", "WI"), ("Wausau", "WI"), ("Campbell", "WI"), ("Shelby", "WI"),
    ("Middleton", "WI"), ("Manitowoc", "WI"),
    # WY
    ("Foxpark", "WY"), ("Archer", "WY"), ("Quealy", "WY"), ("Riverton", "WY"),
    ("Jackson", "WY"), ("Evanston", "WY"), ("Lander", "WY"), ("Willwood", "WY"),
    ("Douglas", "WY"), ("Orin", "WY"),
]

# Default: no per-source agent kwargs. The bounded verification run below
# populates this for FL/NC record limits; production runs leave it empty.
AGENT_KWARGS: dict = {}

# ── Phase 10 verification run (env-gated) ───────────────────────────────────
# Launch a server with HOS_VERIFY_RUN=1 to scope the scrape to a small,
# fast, multi-region set so the whole stack can be watched end-to-end in the
# Pipeline Theater. Production runs (no env var) are completely unaffected.
if os.environ.get("HOS_VERIFY_RUN") == "1":
    TARGET_CITIES = [
        ("Tampa", "FL"), ("Orlando", "FL"),
        ("Houston", "TX"), ("Austin", "TX"),
        ("Charlotte", "NC"), ("Raleigh", "NC"),
        ("Richmond", "VA"), ("Baltimore", "MD"),
        ("Denver", "CO"), ("Cleveland", "OH"),
    ]
    ENABLED_SOURCES = ["bbb", "state_license_FL", "state_license_NC"]
    AGENT_KWARGS = {
        "state_license_FL": {"record_limit": 200},
        "state_license_NC": {"record_limit": 60, "cities": ["Charlotte", "Raleigh"]},
    }


# ── Expansion run: new cities + remodeling terms (env-gated) ───────────────
# Set HOS_EXPANSION_RUN=1. Production behaviour without it is unchanged.
#
# WHY THIS EXISTS
# The 500-city x 12-query flooring sweep is finished: 5,940 of 6,000 targets
# are in data/bbb_targets_done.txt. Re-running the same config returns leads we
# already hold. Two levers are left, and both are measured rather than guessed.
#
#   1. Cities. data/target_cities_expanded.txt is 1,272 markets BBB has proven
#      it holds flooring businesses in -- they appear in the corpus as metro
#      spillover from a nearby search, but were never searched directly. The
#      hand-built list skipped Phoenix, Denver, Miami, Portland, Omaha, St
#      Louis, Oklahoma City and Memphis entirely.
#
#   2. Remodeling terms. BBB_QUERIES has no remodel query at all, yet
#      "Bathroom Remodel" (9,056) and "Kitchen Remodel" (9,033) are already the
#      #2 and #3 categories in the corpus, collected purely as a side effect of
#      flooring searches. Asking for them directly is the single highest-yield
#      change available.
#
# Kept OUT deliberately: roofing, siding, painting, decks, drywall. They rank
# high in the corpus for the same incidental reason, but they are not the
# niche, and every one of them is a lead a caller burns a dial on and hangs up.
import os as _os

if _os.environ.get("HOS_EXPANSION_RUN") == "1":
    # 48 candidates measured live against Atlanta, Dallas, Phoenix, Cleveland
    # and Sacramento on 2026-09-30 (scripts/refine_queries.py). Ordered by
    # in-niche results per page, so a run cut short still got the best terms.
    #
    # This REPLACES the flooring list rather than extending it. Nine of the old
    # terms measured as restatements of a survivor and three fall below the
    # precision floor; all twelve are already swept across the original 500
    # cities, so retiring them costs nothing.
    #
    # Dropped as duplicates (page-1 overlap with the term that absorbed them):
    #   floor hardwood 93% / flooring hardwood 90%  -> Hardwood Floor Contractors
    #   Laminate Floors 99% / carpet flooring 88%   -> Laminate Flooring
    #   Bathroom Remodel 97% / Bathroom Remodeling 92%
    #     / Kitchen Remodel 85%                     -> Bathroom Remodelers
    #   Kitchen Design 81%                          -> Bathroom Design
    #   Floor Waxing 82%                            -> Floor Refinishing
    #
    # Dropped on precision (<45% in-niche), with what they actually drag in:
    #   Interior Contractors 29%  - 33 painting, 9 roofing
    #   Whole House Remodeling 36%
    #   Tile Contractors 41%      - 31 roofing
    #
    # "Bathroom Remodelers" beating "Bathroom Remodel" looks like a typo and is
    # not: 97% the same results at higher precision. Keep the plural.
    BBB_QUERIES = [
        "Hardwood Floor Contractors",      # 89.3% in-niche
        "Kitchen and Bath Remodeling",     # 86.7%
        "Vinyl Flooring",                  # 85.3%
        "Basement Finishing",              # 85.1%
        "Laminate Flooring",               # 84.0%
        "Flooring Contractors",            # 82.7%
        "custom flooring",                 # 82.7%
        "Ceramic Tile Contractors",        # 82.7%
        "New Carpets",                     # 82.7%
        "Floor Coverings",                 # 81.3%
        "Tile and Marble",                 # 81.3%
        "Home Additions",                  # 81.3%
        "Kitchen Cabinets",                # 81.3%
        "Bathroom Remodelers",             # 80.0%
        "Countertops",                     # 78.7%
        "Bathroom Design",                 # 77.3%
        "Floor Refinishing",               # 76.0%
        "Floor Installation",              # 74.7%
        "Basement Remodeling",             # 74.7%
        "floor restoration",               # 72.0%
        "Home Renovation",                 # 72.0%
        "Rubber Flooring",                 # 70.7%  was 0-3% pre-allowlist
        "Interior Remodeling",             # 70.7%
        "Cabinets",                        # 69.3%
        "General Contractor",              # 69.3%  see scoring/niche.py
        "Hardwood Floor Maintenance",      # 68.0%
        "carpet installation",             # 66.7%
        "Finish Carpentry",                # 66.7%
        "Floor Removal",                   # 65.3%
        "Resurfacing and Refinishing",     # 65.3%
        "Tile Installation",               # 62.7%
        "Remodeling",                      # 60.0%
        "Home Improvement",                # 58.7%
        "Floor Resurfacing",               # 57.3%
        "Epoxy Floor Coating",             # 49.3%
        "Remodel Contractors",             # 46.7%
    ]

    _expanded_path = _os.path.join("data", "target_cities_expanded.txt")
    _expanded = []
    if _os.path.exists(_expanded_path):
        with open(_expanded_path, encoding="utf-8") as _f:
            for _line in _f:
                _line = _line.strip()
                if not _line or _line.startswith("#"):
                    continue
                _parts = _line.split("|")
                if len(_parts) >= 2:
                    _expanded.append((_parts[0], _parts[1].upper()))

    # NEW markets first, in descending observed density; the original 500 last.
    #
    # The reverse order was the obvious one and it was wrong. The old ledger
    # (bbb_targets_done.txt) only covers the 12 retired flooring terms, so the
    # original 500 cities do NOT get skipped -- they re-run under 36 new terms
    # and return mostly businesses the corpus already holds. Measured: five
    # already-swept Florida cities yielded 585 net-new each, against ~900 for
    # never-searched markets. Same cost, two thirds the return, and they were
    # sitting at the front of the queue.
    #
    # Density order within the new markets matters for the same reason: a run
    # that stops early -- a block, a credit ceiling, a closed laptop -- should
    # have spent its time on Phoenix and Omaha, not on the thin tail.
    _seen = set()
    TARGET_CITIES = [
        _c for _c in (_expanded + list(TARGET_CITIES))
        if not (_c in _seen or _seen.add(_c))
    ]
