import os
import time
import re
import email
import logging
import json

from imapclient import IMAPClient
from email.header import decode_header
from email import policy
from urllib.parse import urlparse
from bs4 import BeautifulSoup

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger('IMAPClient')

# -----------------------------------------------------------------------------
# 1) Load credentials
# -----------------------------------------------------------------------------
HOST = 'imap.gmail.com'
POLL_INTERVAL = 1  # Check every second
LINK_FILE     = os.environ.get('JSON_PATH', 'links.json')
TARGET_URL = 'https://icare.ridehealth.com/'

# -----------------------------------------------------------------------------
# 2) Improved header decoder
# -----------------------------------------------------------------------------
def decode_mime(hdr):
    if not hdr:
        return ""
    try:
        decoded = decode_header(hdr)
        parts = []
        for part, charset in decoded:
            if isinstance(part, bytes):
                parts.append(part.decode(charset or 'utf-8', errors='replace'))
            else:
                parts.append(str(part))
        return "".join(parts)
    except Exception:
        return hdr

# -----------------------------------------------------------------------------
# 3) Extract email body content
# -----------------------------------------------------------------------------
def extract_body(msg):
    text_parts = []
    html_parts = []

    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp  = str(part.get("Content-Disposition") or "")
            if "attachment" in disp:
                continue
            payload = part.get_payload(decode=True) or b""
            charset = part.get_content_charset() or "utf-8"
            chunk = payload.decode(charset, errors="replace")
            if ctype == "text/plain":
                text_parts.append(chunk)
            elif ctype == "text/html":
                html_parts.append(chunk)
    else:
        # single‑part message
        ctype   = msg.get_content_type()
        payload = msg.get_payload(decode=True) or b""
        charset = msg.get_content_charset() or "utf-8"
        body    = payload.decode(charset, errors="replace")
        if ctype == "text/plain":
            text_parts.append(body)
        elif ctype == "text/html":
            html_parts.append(body)

    if text_parts:
        body = "\n".join(text_parts)
    elif html_parts:
        soup = BeautifulSoup("".join(html_parts), "html.parser")
        for a in soup.find_all("a", href=True):
            a.replace_with(a["href"])
        body = soup.get_text(separator="\n")
    else:
        body = ""

    return re.sub(r"\s+", " ", body).strip()

# -----------------------------------------------------------------------------
# 4) Extract and store target links
# -----------------------------------------------------------------------------
def extract_and_store_links(body, existing_links):
    if not body:
        return existing_links

    # ── Reload the up‑to‑date file so we don't clobber flags set by other processes ──
    existing_links = load_existing_links()

    # Find all target links in the body
    pattern = re.escape(TARGET_URL) + r'[^\s<>"]+'
    found_links = re.findall(pattern, body)

    # Clean links
    cleaned_links = []
    for link in found_links:
        clean_link = re.sub(r'[.,;:!?<>"]+$', '', link)
        parsed = urlparse(clean_link)
        if parsed.scheme and parsed.netloc:
            cleaned_links.append(clean_link)

    # Add new ones
    new_links = []
    for link in cleaned_links:
        if not any(entry['url'] == link for entry in existing_links):
            new_links.append({'url': link, 'processed': False})
            logger.info(f"Found new link: {link}")

    # Merge & save
    if new_links:
        existing_links.extend(new_links)
        with open(LINK_FILE, 'w') as f:
            json.dump(existing_links, f, indent=2)
        logger.info(f"Saved {len(new_links)} new links to {LINK_FILE}")

    return existing_links

# -----------------------------------------------------------------------------
# 5) Fetch and process new emails
# -----------------------------------------------------------------------------
def fetch_and_process(client, existing_links):
    try:
        messages = client.search(['UNSEEN'])
        if not messages:
            return existing_links, 0

        logger.info(f"Found {len(messages)} new messages")

        for uid in messages:
            try:
                response = client.fetch(uid, ['RFC822', 'FLAGS'])
                msg_data = response[uid]
                raw_message = msg_data[b'RFC822']
                msg = email.message_from_bytes(raw_message, policy=policy.default)

                sender  = decode_mime(msg.get('From', ''))
                subject = decode_mime(msg.get('Subject', ''))
                date    = msg.get('Date', '')
                body    = extract_body(msg)

                existing_links = extract_and_store_links(body, existing_links)

                preview = (body[:250] + '...') if len(body) > 250 else body
                print(f"\n📨 New mail at {date}")
                print(f"From: {sender}")
                print(f"Subject: {subject}")
                print(f"Content:\n{preview}" if body else "Content: [No plain text body found]")
                print("-" * 50)

                client.add_flags(uid, [IMAPClient.SEEN])
                logger.info(f"Marked UID {uid} as read")

            except Exception as e:
                logger.error(f"Error processing UID {uid}: {e}")

        return existing_links, len(messages)

    except Exception as e:
        logger.error(f"Fetch error: {e}")
        return existing_links, 0

# -----------------------------------------------------------------------------
# 6) Load existing links from file
# -----------------------------------------------------------------------------
def load_existing_links():
    if os.path.exists(LINK_FILE):
        try:
            with open(LINK_FILE, 'r') as f:
                data = json.load(f)
            # upgrade old format (list of URLs) → new format
            if data and isinstance(data[0], str):
                return [{'url': url, 'processed': False} for url in data]
            return data
        except Exception as e:
            logger.warning(f"Could not load links file: {e}")
    return []

# -----------------------------------------------------------------------------
# 7) Main polling loop with IDLE support
# -----------------------------------------------------------------------------
def link_fetcher(username, password):
    existing_links = load_existing_links()
    logger.info(f"Loaded {len(existing_links)} existing links from {LINK_FILE}")

    print(f"🟠 Connecting to {HOST}...")
    try:
        with IMAPClient(HOST, ssl=True, timeout=30) as client:
            client.login(username, password)
            client.select_folder('INBOX', readonly=False)

            print(f"🟢 Listening for new emails (using IDLE mode)...")
            print("Press Ctrl-C to quit")

            try:
                while True:
                    try:
                        client.idle()
                        responses = client.idle_check(timeout=POLL_INTERVAL)
                        if responses:
                            logger.debug(f"Server notifications: {responses}")
                    except Exception as e:
                        logger.error(f"IDLE error: {e}")
                    finally:
                        try:
                            client.idle_done()
                        except Exception as e:
                            logger.error(f"Error exiting IDLE: {e}")

                    existing_links, _ = fetch_and_process(client, existing_links)

            except KeyboardInterrupt:
                print("\n🛑 Stopped by user")

    except Exception as e:
        logger.error(f"Connection failed: {e}")
        logger.info("Troubleshooting steps:")
        logger.info("1. Enable IMAP in Gmail settings")
        logger.info("2. Verify app password is correct")
        logger.info("3. Check account security alerts: https://security.google.com/settings/security/activity")

if __name__ == '__main__':
    user_email    = "[EMAIL_ADDRESS]"
    user_password = "[PASSWORD]"
    link_fetcher(user_email, user_password)
