"""
One-time generator for data/npa_timezone.json — area code -> timezone -> IST
call window. Run directly: `python generate_npa_timezone.py`.

Strategy:
  1. KNOWN_AREA_CODES maps every real, currently-assigned NANP area code
     (US states + DC + PR + USVI) to its state and timezone. This is the
     part that matters for correctness — these are the codes real leads
     will actually have.
  2. To satisfy the "all valid NANP area codes" coverage requirement
     (~800 possible N[0-9][0-9] combinations where N is 2-9), every
     remaining unassigned-but-NANP-valid combination is filled with a
     placeholder entry (state="", tz=default Eastern) so lookups never
     KeyError — core/npa_timezone.py's get_call_window() still prefers
     the real entries above for every code that matters.
"""

import json

# Target local hour at which a US owner should be called. The IST call window
# for every area code is derived from this + the area code's *standard* UTC
# offset (we intentionally use standard time, not DST — a fixed window the rep
# can rely on year-round). Changed 7 -> 8 on 2026-06-28: 8am local is less
# aggressive (the owner is at the shop, not just walking in). Bumping this one
# number and re-running regenerates the whole dataset.
BASE_LOCAL_HOUR = 8

IST_OFFSET_MIN = 5 * 60 + 30  # India Standard Time = UTC+5:30

# state -> IANA timezone. The call window is computed (see _window_for_tz),
# not hardcoded, so it always tracks BASE_LOCAL_HOUR.
STATE_TZ = {
    # Eastern
    "CT": "America/New_York", "DE": "America/New_York", "DC": "America/New_York",
    "FL": "America/New_York", "GA": "America/New_York", "IN": "America/New_York",
    "KY": "America/New_York", "ME": "America/New_York", "MD": "America/New_York",
    "MA": "America/New_York", "MI": "America/New_York", "NH": "America/New_York",
    "NJ": "America/New_York", "NY": "America/New_York", "NC": "America/New_York",
    "OH": "America/New_York", "PA": "America/New_York", "RI": "America/New_York",
    "SC": "America/New_York", "VT": "America/New_York", "VA": "America/New_York",
    "WV": "America/New_York",
    "PR": "America/Puerto_Rico", "VI": "America/Puerto_Rico",
    # Central
    "AL": "America/Chicago", "AR": "America/Chicago", "IL": "America/Chicago",
    "IA": "America/Chicago", "KS": "America/Chicago", "LA": "America/Chicago",
    "MN": "America/Chicago", "MS": "America/Chicago", "MO": "America/Chicago",
    "NE": "America/Chicago", "ND": "America/Chicago", "OK": "America/Chicago",
    "SD": "America/Chicago", "TN": "America/Chicago", "TX": "America/Chicago",
    "WI": "America/Chicago",
    # Mountain
    "AZ": "America/Phoenix", "CO": "America/Denver", "ID": "America/Denver",
    "MT": "America/Denver", "NM": "America/Denver", "UT": "America/Denver",
    "WY": "America/Denver",
    # Pacific
    "CA": "America/Los_Angeles", "NV": "America/Los_Angeles",
    "OR": "America/Los_Angeles", "WA": "America/Los_Angeles",
    # Alaska / Hawaii
    "AK": "America/Anchorage", "HI": "Pacific/Honolulu",
}


def _format_ist(total_min: int) -> str:
    """Minutes-after-midnight (IST) -> 'H:MM AM/PM IST'."""
    total_min %= 24 * 60
    hour24, minute = divmod(total_min, 60)
    suffix = "AM" if hour24 < 12 else "PM"
    hour12 = hour24 % 12 or 12
    return f"{hour12}:{minute:02d} {suffix} IST"


def _window_for_tz(tz: str) -> str:
    """IST call window for BASE_LOCAL_HOUR local time in `tz` (standard offset).
    UTC = local - offset; IST = UTC + 5:30."""
    offset_std, _ = _offsets_for_tz(tz)
    utc_min = (BASE_LOCAL_HOUR - offset_std) * 60
    return _format_ist(utc_min + IST_OFFSET_MIN)

# Real, currently-assigned NANP geographic area code -> state.
KNOWN_AREA_CODES = {
    # AL
    "205": "AL", "251": "AL", "256": "AL", "334": "AL", "938": "AL", "659": "AL",
    # AK
    "907": "AK",
    # AZ
    "480": "AZ", "520": "AZ", "602": "AZ", "623": "AZ", "928": "AZ",
    # AR
    "479": "AR", "501": "AR", "870": "AR",
    # CA
    "209": "CA", "213": "CA", "279": "CA", "310": "CA", "323": "CA", "341": "CA",
    "408": "CA", "415": "CA", "424": "CA", "442": "CA", "510": "CA", "530": "CA",
    "559": "CA", "562": "CA", "619": "CA", "626": "CA", "628": "CA", "650": "CA",
    "657": "CA", "661": "CA", "669": "CA", "707": "CA", "714": "CA", "747": "CA",
    "760": "CA", "805": "CA", "818": "CA", "820": "CA", "831": "CA", "840": "CA",
    "858": "CA", "909": "CA", "916": "CA", "925": "CA", "949": "CA", "951": "CA",
    # CO
    "303": "CO", "719": "CO", "720": "CO", "970": "CO", "983": "CO",
    # CT
    "203": "CT", "475": "CT", "860": "CT", "959": "CT",
    # DE
    "302": "DE",
    # DC
    "202": "DC",
    # FL
    "239": "FL", "305": "FL", "321": "FL", "352": "FL", "386": "FL", "407": "FL",
    "561": "FL", "656": "FL", "689": "FL", "727": "FL", "754": "FL", "772": "FL",
    "786": "FL", "813": "FL", "850": "FL", "863": "FL", "904": "FL", "941": "FL",
    "954": "FL",
    # GA
    "229": "GA", "404": "GA", "470": "GA", "478": "GA", "678": "GA", "706": "GA",
    "762": "GA", "770": "GA", "912": "GA", "943": "GA",
    # HI
    "808": "HI",
    # ID
    "208": "ID", "986": "ID",
    # IL
    "217": "IL", "224": "IL", "309": "IL", "312": "IL", "331": "IL", "447": "IL",
    "464": "IL", "618": "IL", "630": "IL", "708": "IL", "773": "IL", "779": "IL",
    "815": "IL", "847": "IL", "861": "IL", "872": "IL",
    # IN
    "219": "IN", "260": "IN", "317": "IN", "463": "IN", "574": "IN", "765": "IN",
    "812": "IN", "930": "IN",
    # IA
    "319": "IA", "515": "IA", "563": "IA", "641": "IA", "712": "IA",
    # KS
    "316": "KS", "620": "KS", "785": "KS", "913": "KS",
    # KY
    "270": "KY", "364": "KY", "502": "KY", "606": "KY", "859": "KY",
    # LA
    "225": "LA", "318": "LA", "337": "LA", "504": "LA", "985": "LA",
    # ME
    "207": "ME",
    # MD
    "240": "MD", "301": "MD", "410": "MD", "443": "MD", "667": "MD",
    # MA
    "339": "MA", "351": "MA", "413": "MA", "508": "MA", "617": "MA", "774": "MA",
    "781": "MA", "857": "MA", "978": "MA",
    # MI
    "231": "MI", "248": "MI", "269": "MI", "313": "MI", "517": "MI", "586": "MI",
    "616": "MI", "734": "MI", "810": "MI", "906": "MI", "947": "MI", "989": "MI",
    # MN
    "218": "MN", "320": "MN", "507": "MN", "612": "MN", "651": "MN", "763": "MN",
    "952": "MN",
    # MS
    "228": "MS", "601": "MS", "662": "MS", "769": "MS",
    # MO
    "314": "MO", "417": "MO", "573": "MO", "636": "MO", "660": "MO", "816": "MO",
    # MT
    "406": "MT",
    # NE
    "308": "NE", "402": "NE", "531": "NE",
    # NV
    "702": "NV", "725": "NV", "775": "NV",
    # NH
    "603": "NH",
    # NJ
    "201": "NJ", "551": "NJ", "609": "NJ", "640": "NJ", "732": "NJ", "848": "NJ",
    "856": "NJ", "862": "NJ", "908": "NJ", "973": "NJ",
    # NM
    "505": "NM", "575": "NM",
    # NY
    "212": "NY", "315": "NY", "332": "NY", "347": "NY", "363": "NY", "516": "NY",
    "518": "NY", "585": "NY", "607": "NY", "631": "NY", "646": "NY", "680": "NY",
    "716": "NY", "718": "NY", "838": "NY", "845": "NY", "914": "NY", "917": "NY",
    "929": "NY", "934": "NY",
    # NC
    "252": "NC", "336": "NC", "704": "NC", "743": "NC", "828": "NC", "910": "NC",
    "919": "NC", "980": "NC", "984": "NC",
    # ND
    "701": "ND",
    # OH
    "216": "OH", "220": "OH", "234": "OH", "330": "OH", "380": "OH", "419": "OH",
    "440": "OH", "513": "OH", "567": "OH", "614": "OH", "740": "OH", "937": "OH",
    # OK
    "405": "OK", "539": "OK", "580": "OK", "918": "OK",
    # OR
    "458": "OR", "503": "OR", "541": "OR", "971": "OR",
    # PA
    "215": "PA", "223": "PA", "267": "PA", "272": "PA", "412": "PA", "445": "PA",
    "484": "PA", "570": "PA", "610": "PA", "717": "PA", "724": "PA", "814": "PA",
    "835": "PA", "878": "PA",
    # PR
    "787": "PR", "939": "PR",
    # RI
    "401": "RI",
    # SC
    "803": "SC", "839": "SC", "843": "SC", "854": "SC", "864": "SC",
    # SD
    "605": "SD",
    # TN
    "423": "TN", "615": "TN", "629": "TN", "731": "TN", "865": "TN", "901": "TN",
    "931": "TN",
    # TX
    "210": "TX", "214": "TX", "254": "TX", "281": "TX", "325": "TX", "346": "TX",
    "361": "TX", "409": "TX", "430": "TX", "432": "TX", "469": "TX", "512": "TX",
    "682": "TX", "713": "TX", "726": "TX", "737": "TX", "806": "TX", "817": "TX",
    "830": "TX", "832": "TX", "903": "TX", "915": "TX", "936": "TX", "940": "TX",
    "956": "TX", "972": "TX", "979": "TX",
    # UT
    "385": "UT", "435": "UT", "801": "UT",
    # VT
    "802": "VT",
    # VA
    "276": "VA", "434": "VA", "540": "VA", "571": "VA", "703": "VA", "757": "VA",
    "804": "VA", "826": "VA", "948": "VA",
    # VI
    "340": "VI",
    # WA
    "206": "WA", "253": "WA", "360": "WA", "425": "WA", "509": "WA", "564": "WA",
    # WV
    "304": "WV", "681": "WV",
    # WI
    "262": "WI", "414": "WI", "534": "WI", "608": "WI", "715": "WI", "920": "WI",
    # WY
    "307": "WY",
}


def generate() -> dict:
    out = {}

    # 1. Known, accurate area codes first
    for code, state in KNOWN_AREA_CODES.items():
        tz = STATE_TZ[state]
        offset_std, offset_dst = _offsets_for_tz(tz)
        out[code] = {
            "state": state, "tz": tz,
            "utc_offset_std": offset_std, "utc_offset_dst": offset_dst,
            "call_window_ist": _window_for_tz(tz),
        }

    # 2. Fill every remaining NANP-valid N0X-N9X combination (first digit
    #    2-9, second+third digit 0-9 => 800 possible codes) with a
    #    placeholder so lookups never KeyError. get_call_window() in
    #    core/npa_timezone.py still falls back to Eastern for these.
    for first in range(2, 10):
        for second in range(0, 10):
            for third in range(0, 10):
                code = f"{first}{second}{third}"
                if code in out:
                    continue
                out[code] = {
                    "state": "", "tz": "America/New_York",
                    "utc_offset_std": -5, "utc_offset_dst": -4,
                    "call_window_ist": _window_for_tz("America/New_York"),
                }
    return out


def _offsets_for_tz(tz: str) -> tuple[int, int]:
    return {
        "America/New_York": (-5, -4),
        "America/Puerto_Rico": (-4, -4),
        "America/Chicago": (-6, -5),
        "America/Phoenix": (-7, -7),
        "America/Denver": (-7, -6),
        "America/Los_Angeles": (-8, -7),
        "America/Anchorage": (-9, -8),
        "Pacific/Honolulu": (-10, -10),
    }[tz]


if __name__ == "__main__":
    import os

    data = generate()
    os.makedirs("data", exist_ok=True)
    with open("data/npa_timezone.json", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    print(f"Wrote data/npa_timezone.json with {len(data)} entries "
          f"({len(KNOWN_AREA_CODES)} real area codes, "
          f"{len(data) - len(KNOWN_AREA_CODES)} NANP-valid placeholders).")
