import os
from http.cookies import SimpleCookie
from time import sleep, time

import requests
from sync_schedule import GRID_URL, SCHEDULE_URL, check_response, schedule_period

value = os.environ.get("CACS_SESSION_COOKIE", "").strip()
if not value:
    raise SystemExit("CACS secret absent")
original = SimpleCookie()
original.load(value)
if not original:
    raise SystemExit("CACS secret is not a Cookie header value")

def inspect(label, response):
    check_response(response, label)
    cookies = [c for c in response.cookies if not c.is_expired(time()) and c.value]
    matching = [c for c in cookies if c.name in original]
    changed = [c for c in matching if c.value != original[c.name].value]
    has_set_cookie = "Set-Cookie" in response.headers
    print(f"CACS {label}: HTTP {response.status_code}; Set-Cookie={has_set_cookie}; "
          f"matching={len(matching)}; rotated={len(changed)}; "
          f"matching_with_expiry={sum(c.expires is not None for c in matching)}",
          flush=True)

try:
    with requests.Session() as session:
        session.headers.update({"Cookie": value, "Referer": SCHEDULE_URL})
        page = session.get(SCHEDULE_URL, allow_redirects=False, timeout=12)
        inspect("schedule page", page)
        schedule_period(page.text)
        sleep(1.5)
        grid = session.post(GRID_URL, data={"page": 1, "limit": 10, "AcademicGroups": "м104"},
                            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
                            allow_redirects=False, timeout=12)
        inspect("filtered table", grid)
        data = grid.json()
        if not isinstance(data, dict) or not data.get("records"):
            raise ValueError("CACS did not return schedule rows")
        print("CACS verified: authenticated table records returned")
except (requests.RequestException, ValueError):
    raise SystemExit("CACS check failed; response details and credentials withheld") from None
