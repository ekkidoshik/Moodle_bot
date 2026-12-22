"""Read the authenticated CACS table and normalize its rows for the bot."""

from base64 import urlsafe_b64encode
from datetime import date, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.cookies import CookieError, SimpleCookie
import logging
import os
import re
from time import monotonic, sleep, time

import requests
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from import_schedule import GROUPS, KIND_HEADERS, build_snapshot, known_lesson_kind, lesson_kind, statistics_codes


ORIGIN = "https://my.econ.msu.ru"
SCHEDULE_URL = ORIGIN + "/cacs"
GRID_URL = ORIGIN + "/Teacher/GetData"
PAGE_SIZE = 100
# Leave room below the observed limit of 20 table requests.
MAX_GRID_REQUESTS = 18
PAGE_INTERVAL = 1.5
DEFAULT_COOLDOWN = 3600
MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
FIELDS = {
    "Дата": "datestr",
    "Время": "pstart",
    "Аудитория": "A2",
    "Цикл": "C2",
    "Дисциплина": "D2",
    "Преподаватели": "prs",
    "Группы": "AcademicGroups",
}
GROUP_FILTERS = tuple(dict.fromkeys(
    code for group, english in GROUPS.values()
    for code in (group, english, *statistics_codes(english))
))



# Recognize the type in the authorized grid response, without deriving it from
# the subject, teacher, group size or the lesson's position in the timetable.
# CACS may return a named column or an opaque field with a text label.
KIND_FIELD_NAMES = {re.sub(r"[^\w]", "", name.casefold()).replace("_", "") for name in (
    *KIND_HEADERS, "LessonType", "LessonTypeName", "ClassType", "ClassTypeName",
    "ActivityType", "ActivityTypeName", "EventType", "EventTypeName",
    "LessonKind", "LessonKindName", "TypeName", "KindName", "StudyType", "StudyTypeName",
    "SessionType", "SessionTypeName", "TrainingType", "TrainingTypeName",
)}
NON_KIND_FIELDS = set(FIELDS.values()) | {"UID", "SectorName", "Sector", "C2", "D2"}


def grid_lesson_kind(row):
    explicit = []
    detected = []
    for field, value in row.items():
        if field in NON_KIND_FIELDS or not isinstance(value, str):
            continue
        name = re.sub(r"[^\w]", "", field.casefold()).replace("_", "")
        if name in KIND_FIELD_NAMES:
            kind = lesson_kind(value)
            if kind:
                explicit.append((field, kind))
        else:
            kind = known_lesson_kind(value)
            if kind:
                detected.append((field, kind))
    candidates = explicit or detected
    if candidates and len({kind for _, kind in candidates}) == 1:
        return candidates[0]
    return None, ""


class ScheduleHeader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_text = True
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.in_text = False

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.in_text = True

    def handle_data(self, data):
        if self.in_text:
            self.text.append(data)


def schedule_period(html):
    parser = ScheduleHeader()
    parser.feed(html)
    dates = re.search(
        r"Расписание\s+с\s+(\d{1,2})\s+([а-я]+)\s+(\d{4})\s+по\s+(\d{1,2})\s+([а-я]+)\s+(\d{4})",
        " ".join(" ".join(parser.text).split()),
        re.IGNORECASE,
    )
    if not dates:
        raise ValueError("CACS не указал период текущего расписания")
    d1, m1, y1, d2, m2, y2 = dates.groups()
    start = date(int(y1), MONTHS.index(m1.lower()) + 1, int(d1))
    end = date(int(y2), MONTHS.index(m2.lower()) + 1, int(d2))
    if end < start:
        raise ValueError("Некорректный период расписания CACS")
    return start, end


class ScheduleRateLimited(ValueError):
    def __init__(self, source, retry_after):
        delay = DEFAULT_COOLDOWN
        if retry_after:
            try:
                delay = int(retry_after)
            except ValueError:
                try:
                    retry_time = parsedate_to_datetime(retry_after)
                    if retry_time.tzinfo is None:
                        retry_time = retry_time.replace(tzinfo=timezone.utc)
                    delay = retry_time.timestamp() - time()
                except (TypeError, ValueError, OverflowError):
                    pass
        self.delay = max(60, delay)
        super().__init__(f"CACS ограничил запросы на этапе «{source}» (HTTP 429)")


class ScheduleAuthRequired(ValueError):
    def __init__(self, opening):
        self.opening = opening
        super().__init__("CACS требует действующую авторизованную сессию")


def schedule_session_cipher(seed, worker_secret):
    # Исходный cookie остаётся в GitHub Secret. Одного секрета Worker для расшифровки недостаточно.
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=worker_secret.encode(),
               info=b"moodle-bot/cacs-session/v1").derive(seed.encode())
    return Fernet(urlsafe_b64encode(key))


def check_response(response, source, *, opening=False):
    if response.status_code == 429:
        raise ScheduleRateLimited(source, response.headers.get("Retry-After"))
    if response.is_redirect or response.status_code in {401, 403}:
        raise ScheduleAuthRequired(opening)
    if not response.ok:
        raise ValueError(f"CACS вернул HTTP {response.status_code} на этапе «{source}»")


def fetch_snapshot(cookie):
    deadline = monotonic() + 120
    jar = SimpleCookie()
    try:
        jar.load(cookie)
    except CookieError:
        raise ValueError("Некорректный формат cookie CACS") from None
    if not jar:
        raise ValueError("Некорректный формат cookie CACS")
    values = {name: morsel.coded_value for name, morsel in jar.items()}
    with requests.Session() as session:
        session.headers.update({"Cookie": cookie, "Referer": SCHEDULE_URL})

        def renew_cookie(response, **_):
            if response.status_code != 200:
                return
            changed = False
            for item in response.cookies:
                if (item.name in values and item.value and not item.is_expired(time()) and
                        item.value != values[item.name]):
                    values[item.name] = item.value
                    changed = True
            if changed:
                session.headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in values.items())

        session.hooks["response"].append(renew_cookie)
        page = session.get(SCHEDULE_URL, allow_redirects=False, timeout=10)
        check_response(page, "открытие расписания", opening=True)
        start, end = schedule_period(page.text)
        budget = iter(range(MAX_GRID_REQUESTS))
        records = [row for code in GROUP_FILTERS for row in fetch_group_rows(session, code, deadline, budget)]
        renewed = session.headers["Cookie"]
    snapshot = build_snapshot(records, start, end, require_all_groups=False)
    lessons = [lesson for group in snapshot["groups"].values() for lesson in group]
    typed = sum(bool(lesson.get("kind")) for lesson in lessons)
    fields = sorted({row["_kind_field"] for row in records if row.get("_kind_field")})
    logging.getLogger(__name__).info("CACS: вид занятия получен для %d из %d пар; поля: %s",
                                    typed, len(lessons), ", ".join(fields) or "не найдены")
    if not any(snapshot["groups"].values()):
        raise ValueError("В текущем расписании CACS нет ни одной пары для групп бота")
    return snapshot, renewed


def fetch_group_rows(session, code, deadline, budget):
    seen = set()
    total = None
    number = 1
    while True:
        if next(budget, None) is None:
            raise ValueError("Достигнут предел запросов таблицы CACS за одну проверку")
        sleep(PAGE_INTERVAL)
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ValueError("CACS не вернул все страницы за отведённое время")
        response = session.post(
            GRID_URL, data={"page": number, "limit": PAGE_SIZE, "AcademicGroups": code},
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
            allow_redirects=False, timeout=min(remaining, 10),
        )
        check_response(response, f"фильтр {code}, страница {number}")
        try:
            payload = response.json()
        except ValueError:
            raise ValueError("Вместо JSON таблицы CACS вернул другую страницу") from None
        if not isinstance(payload, dict):
            raise ValueError("Изменился формат ответа таблицы CACS")
        page_rows = payload.get("records")
        page_total = payload.get("total")
        if type(page_total) is not int or page_total < 0:
            raise ValueError("CACS не подтвердил количество занятий")
        if page_rows is None and page_total == 0:
            page_rows = []
        if not isinstance(page_rows, list):
            raise ValueError("Изменился формат ответа таблицы CACS")
        if total is None:
            total = page_total
        if page_total != total:
            raise ValueError("Расписание CACS изменилось во время чтения страниц")
        for row in page_rows:
            if not isinstance(row, dict) or not all(field in row for field in FIELDS.values()):
                raise ValueError("В строке CACS отсутствуют поля расписания")
            if code.casefold() not in str(row["AcademicGroups"] or "").casefold():
                raise ValueError(f"CACS не применил фильтр по группе {code}")
            uid = row.get("UID")
            if uid is None or str(uid) in seen:
                raise ValueError("CACS вернул строки без идентификаторов или повторил страницу")
            seen.add(str(uid))
            record = {label: str(row[field] or "") for label, field in FIELDS.items()}
            field, kind = grid_lesson_kind(row)
            if kind:
                record["Вид занятия"] = kind
                record["_kind_field"] = field
            yield record
        if len(seen) == total:
            return
        if len(seen) > total or not page_rows:
            raise ValueError("CACS вернул неполный набор строк расписания")
        number += 1


if __name__ == "__main__":
    cookie = os.getenv("CACS_SESSION_COOKIE", "").strip()
    if not cookie:
        raise SystemExit("Задайте CACS_SESSION_COOKIE для проверки доступа.")
    try:
        snapshot, _ = fetch_snapshot(cookie)
    except requests.RequestException:
        raise SystemExit("Ошибка подключения к CACS.") from None
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(f"CACS: {snapshot['from']} — {snapshot['through']}")
    for key, rows in snapshot["groups"].items():
        print(f"{key}: {len(rows)}")
