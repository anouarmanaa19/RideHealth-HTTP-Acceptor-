import time
import json
import os
import logging
from acceptor import acceptor  # Import the acceptor function

# CONFIGURATION
JSON_PATH = os.environ.get('JSON_PATH', 'links.json')
POLL_INTERVAL = float(os.environ.get('POLL_INTERVAL', '1'))  # seconds

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

# ---- JSON Helpers ----
def load_links():
    if not os.path.exists(JSON_PATH):
        return []
    try:
        with open(JSON_PATH, 'r') as f:
            return json.load(f)
    except json.JSONDecodeError:
        logging.error(f"Failed to decode JSON at {JSON_PATH}. Starting with empty list.")
        return []


def save_links(links):
    try:
        with open(JSON_PATH, 'w') as f:
            json.dump(links, f, indent=2)
    except Exception as e:
        logging.error(f"Failed to write JSON to {JSON_PATH}: {e}")

# ---- Processing Loop ----
def json_watcher():
    # Ensure JSON file exists
    if not os.path.exists(JSON_PATH):
        save_links([])

    logging.info(f"Starting watcher. Polling {JSON_PATH} every {POLL_INTERVAL}s.")

    while True:
        # Always load fresh list from disk
        links = load_links()

        # Find the next unprocessed entry
        next_entry = None
        for entry in links:
            if not entry.get('processed', False):
                next_entry = entry
                break

        if not next_entry:
            logging.info("No unprocessed rides found; sleeping...")
            time.sleep(POLL_INTERVAL)
            continue

        url = next_entry.get('url')
        if not url:
            logging.warning("Entry without URL found; marking processed.")
            next_entry['processed'] = True
            save_links(links)
            continue

        try:
            # Use the imported acceptor function
            success = acceptor(url)
            
            # Mark processed in file
            next_entry['processed'] = True
            save_links(links)

            if success:
                logging.info(f"Processed {url}: success")
            else:
                logging.warning(f"Processed {url}: failed")

        except Exception as err:
            logging.error(f"Error processing {url}: {err}")
            # Mark as processed even if error to avoid infinite retry
            next_entry['processed'] = True
            save_links(links)

        # Pause before next
        time.sleep(POLL_INTERVAL)


def main():
    logging.info("Launching JSON watcher...")
    json_watcher()


if __name__ == '__main__':
    main()