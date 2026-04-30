import json
import requests
import websocket
from urllib.parse import urlparse, parse_qs

SHORT_LINK = "https://icare.ridehealth.com/rest/short/121c2c7a"

passenger_rides = set()
fleet_key = None  # populated from auth.upgrade reply

def fetch_redirect_data(link):
    r = requests.get(link, allow_redirects=False)
    r.raise_for_status()
    parsed = urlparse(r.headers["Location"])
    qs = parse_qs(parsed.query)
    token = qs["access_token"][0]
    parts = parsed.path.split("/")
    return token, r.cookies, parts[4], parts[5]

def send_accept(ws, ride_id):
    print(f"[ACCEPT] ride={ride_id}, fleet={fleet_key}")
    ws.send(json.dumps({
        "key": 9,
        "action": "kora.mutation",
        "body": {
            "merge": {
                "ride:offers": {
                    ride_id: { fleet_key: {"status": "accepted"} }
                }
            },
            "delete": {}
        },
        "type": "call",
        "version": 1
    }))
    ws.close()


def on_open(ws, token):
    ws.send(json.dumps({
        "key": 3,
        "action": "auth.upgrade",
        "body": {"token": token},
        "type": "call",
        "version": 1
    }))

def on_message(ws, raw, needed_ts, passenger_id):
    global passenger_rides, fleet_key
    msg = json.loads(raw)
    t, k = msg.get("type"), msg.get("key")

    # 1) capture fleet_key from auth.upgrade reply
    if t == "reply" and k == 3:
        body = msg["body"]
        if body.get("scope") == "fleet":
            fleet_key = body["user"]
            print(f"[AUTH OK] fleet_key = {fleet_key}")
        ws.send(json.dumps({
            "key": 4,
            "action": "kora.subscribe",
            "body": True,
            "type": "call",
            "version": 1
        }))

    # 2) after subscribe, query your passenger’s rides
    elif t == "reply" and k == 4:
        min_ts = needed_ts
        max_ts = str(int(needed_ts) + 24*3600*1000)
        ws.send(json.dumps({
            "key": 5,
            "action": "kora.query",
            "body": {
                "patient:needed:rides": {
                    passenger_id: {"min": min_ts, "max": max_ts}
                }
            },
            "type": "call",
            "version": 1
        }))

    # 3) collect ride IDs
    elif t == "reply" and k == 5:
        data = msg["body"]["merge"]["patient:needed:rides"].get(passenger_id, {})
        for rides in data.values():
            passenger_rides.update(rides.keys())
        # fetch existing offers only for your rides
        ws.send(json.dumps({
            "key": 6,
            "action": "kora.query",
            "body": { "ride:offers": { rid: {} for rid in passenger_rides } },
            "type": "call",
            "version": 1
        }))

    # 4) existing offers → log & accept only your fleet
    elif t == "reply" and k == 6:
        offers = msg["body"]["merge"].get("ride:offers", {})
        for ride_id, fleets in offers.items():
            if isinstance(fleets, dict) and fleet_key in fleets:
                print(f"[EXISTING] ride={ride_id}, fleet={fleet_key}")
                send_accept(ws, ride_id)

    # 5) new offers → log & accept only your fleet
    elif t == "cast" and msg.get("action") == "kora.mutation":
        offers = msg["body"]["merge"].get("ride:offers", {})
        for ride_id, fleets in offers.items():
            if ride_id in passenger_rides and isinstance(fleets, dict) and fleet_key in fleets:
                print(f"[NEW] ride={ride_id}, fleet={fleet_key}")
                send_accept(ws, ride_id)

def run_ws(token, cookies,passenger_id, needed_ts):
    cookie_header = "; ".join(f"{k}={v}" for k,v in cookies.items())
    ws = websocket.WebSocketApp(
        "wss://icare.ridehealth.com/socket",
        header=[
            f"Cookie: {cookie_header}",
            "User-Agent: Mozilla/5.0"
        ],
        on_open=lambda ws: on_open(ws, token),
        on_message=lambda ws, m: on_message(ws, m,needed_ts,passenger_id)
    )
    ws.run_forever()

def acceptor(link):
    token, cookies, passenger_id, needed_ts = fetch_redirect_data(link)
    run_ws(token, cookies, passenger_id, needed_ts)
    return True

if __name__ == "__main__":
    
    acceptor(SHORT_LINK)

