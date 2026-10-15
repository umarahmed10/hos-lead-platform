# -*- coding: utf-8 -*-
"""Pull all 12 caller sheets to local CSV via the service account.

Reading ~60k rows through a chat connector is not viable, and the service
account already exists from the v2 push pipeline. If it has not been granted
access this exits loudly rather than silently returning partial data -- a
half-read roster would quietly bias every number downstream.
"""
import json
import os
import sys

from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build

CREDS = r"C:\Users\umara\Downloads\Files from Claude.ai (1)\Hos_Lead_Platform_v2\hos_lead_platform_v2\data\sheets_service_account.json"
OUT = os.path.join("analysis", "raw")

SHEETS = [
    ("Umar",      "v4",        "1L-xngRsWwOnKnRYI6r7rn2FuHJAd0Zpl1znLGTnb63A", True),
    ("Umar",      "v3",        "1_Z0NWQfIeiRtD7Yprj3fFCIIjAcLH6X37GiKHhwpem0", False),
    ("Yashas",    "v4",        "1h5ugWYOxiWTxnkiWDTGDtvnFYny4STohJk9RKbsLKxQ", True),
    ("Yashas",    "v3",        "1J5jerqMbVeSEi2RH-14Ki11KRnkpGZ-kC1CFx-6DjMw", False),
    ("Yashas",    "v2",        "1mAodIEYbL1ZE6bcKfGizgUOxjIZPZnbcM5SiZ27rS8s", False),
    ("Yashas",    "YashasM",   "1FGWxxKno8bsnqo1yv5h4SRVVw6R3C5poah9r5H5qI1A", False),
    ("Harshit",   "6000",      "1rlEfMss1q3EXlYmJDaZ-olgv9fWV5d0o6PBrvaqMiPA", True),
    ("Danny",     "5000",      "1XqvTuI6NAUaFyBF-bMlTdmq00mhNKgbC5sXUkTmZWOI", True),
    ("Danny",     "3000",      "1jF2Mr_O6xzI_QKlqoRROm4eqHQt8A69KQGQoE3zl-dI", False),
    ("Samad",     "5000",      "1os-uRimyIWg3NGt_ZlbHltfGdd51VHVS4j6162HeHhk", True),
    ("Samad",     "3000",      "116PgONIApIdcb7sGpvyxrRxaA5xLWXRtrnUiDxbCJU4", False),
    ("Cassandra", "7000",      "1mZ0qSXkynd5plcZCGW-HqZenYYnT4ZG-UFuaTdjHnOc", True),
]


def main():
    creds = Credentials.from_service_account_file(
        CREDS, scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    svc = build("sheets", "v4", credentials=creds).spreadsheets()
    os.makedirs(OUT, exist_ok=True)

    ok, failed = [], []
    for caller, tag, sid, live in SHEETS:
        try:
            meta = svc.get(spreadsheetId=sid,
                           fields="properties.title,sheets.properties.title").execute()
        except Exception as e:
            failed.append((caller, tag, sid, str(e)[:120]))
            print("FAIL  {:<10} {:<9} {}".format(caller, tag, str(e)[:90]))
            continue
        tabs = [s["properties"]["title"] for s in meta["sheets"]]
        blob = {"caller": caller, "tag": tag, "id": sid, "live": live,
                "title": meta["properties"]["title"], "tabs": tabs}
        for tab, rng in (("Active Leads", "A1:N"), ("Appointments", "A1:K")):
            if tab not in tabs:
                blob[tab] = None
                continue
            vals = svc.values().get(spreadsheetId=sid,
                                    range="'{}'!{}".format(tab, rng),
                                    valueRenderOption="UNFORMATTED_VALUE",
                                    dateTimeRenderOption="SERIAL_NUMBER"
                                    ).execute().get("values", [])
            blob[tab] = vals
        path = os.path.join(OUT, "{}_{}.json".format(caller, tag))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(blob, f)
        al = len(blob.get("Active Leads") or [])
        ap = len(blob.get("Appointments") or [])
        ok.append((caller, tag, al, ap))
        print("ok    {:<10} {:<9} active {:>6,}  appts {:>4}  tabs {}".format(
            caller, tag, max(al - 1, 0), max(ap - 5, 0), len(tabs)))

    print("\n{} of {} sheets pulled".format(len(ok), len(SHEETS)))
    if failed:
        print("\nINACCESSIBLE -- share these with:")
        print("   hosleadplatform@reflecting-site-492211-m4.iam.gserviceaccount.com")
        for c, t, s, e in failed:
            print("   {:<10} {:<9} {}".format(c, t, s))
        sys.exit(1)


if __name__ == "__main__":
    main()
