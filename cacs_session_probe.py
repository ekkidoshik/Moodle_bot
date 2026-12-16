import os
from http.cookies import SimpleCookie
from time import sleep, time

import requests
from sync_schedule import SCHEDULE_URL, check_response, schedule_period

value = os.environ.get("CACS_SESSION_COOKIE", "").strip()
original = SimpleCookie()
original.load(value)
if not original:
    raise SystemExit("CACS cookie secret absent or invalid")

try:
    with requests.Session() as session:
        first = session.get(SCHEDULE_URL, headers={"Cookie": value}, allow_redirects=False, timeout=12)
        check_response(first, "initial authenticated page")
        schedule_period(first.text)
        rotated = {
            c.name: c.value for c in first.cookies
            if c.name in original and c.value and c.value != original[c.name].value and not c.is_expired(time())
        }
        print(f"CACS rotated matching cookie count: {len(rotated)}", flush=True)
        if rotated:
            sleep(1.5)
            renewed = "; ".join(f"{key}={value}" for key, value in rotated.items())
            second = session.get(SCHEDULE_URL, headers={"Cookie": renewed}, allow_redirects=False, timeout=12)
            if second.is_redirect or second.status_code in {401, 403}:
                print("CACS rotated cookie alone: authentication required", flush=True)
            else:
                check_response(second, "page with only the rotated cookie")
                schedule_period(second.text)
                print("CACS rotated cookie alone: authenticated schedule page returned", flush=True)
except requests.RequestException:
    raise SystemExit("CACS connection failed; details withheld") from None
except ValueError as exc:
    raise SystemExit(str(exc)) from None
