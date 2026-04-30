import sys
import time
import json
import os
import logging
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build

# ─── CONFIG ───────────────────────────────────────────────────────────────────
SERVICE_ACCOUNT_FILE = (
    "supple-rex-467123-m1-c3b8fe81e62b.json"
)
SPREADSHEET_ID = "1stxqe_VDxLW2TKs6cbgiGkp5TXSWFhoGOnnKnL1sap8"
SHEET_NAME     = "Available Offers"
START_ROW      = 7
COLUMN_LETTER  = "B"
LINKS_JSON     = "links.json"
POLL_INTERVAL  = 5  # seconds
SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
# ────────────────────────────────────────────────────────────────────────────────

# configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

def fetch_hyperlinks():
    creds = Credentials.from_service_account_file(SERVICE_ACCOUNT_FILE, scopes=SCOPES)
    service = build("sheets", "v4", credentials=creds, cache_discovery=False)
    data_range = f"{SHEET_NAME}!{COLUMN_LETTER}{START_ROW}:{COLUMN_LETTER}"
    resp = service.spreadsheets().get(
        spreadsheetId=SPREADSHEET_ID,
        ranges=[data_range],
        includeGridData=True,
        fields="sheets(data(rowData(values(formattedValue,hyperlink))))"
    ).execute()
    rows = resp["sheets"][0]["data"][0].get("rowData", [])
    urls = []
    for row in rows:
        cell = row.get("values", [{}])[0]
        url = cell.get("hyperlink") or cell.get("formattedValue", "").strip()
        if url:
            urls.append(url)
    return urls

def load_existing_links():
    if not os.path.isfile(LINKS_JSON):
        return []
    try:
        with open(LINKS_JSON, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        return []

def save_links(data):
    with open(LINKS_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def main():
    while True:
        try:
            sheet_urls = fetch_hyperlinks()
        except Exception as e:
            logging.error(f"[Error] {e}")
            time.sleep(POLL_INTERVAL)
            continue

        # *** Reload the JSON here to pick up any external changes ***
        existing = load_existing_links()
        existing_urls = {entry["url"] for entry in existing}

        new_count = 0
        for url in sheet_urls:
            if url not in existing_urls:
                existing.append({"url": url, "processed": False})
                new_count += 1

        if new_count:
            save_links(existing)
            logging.info(f"Added {new_count} new link(s).")
        else:
            logging.info("No new links.")

        time.sleep(POLL_INTERVAL)

if __name__ == "__main__":
    main()