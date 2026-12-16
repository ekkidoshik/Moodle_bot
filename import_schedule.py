"""Import the complete set of CACS CSV pages for a date range into the bot."""

import argparse
import csv
from datetime import date, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


GROUPS = {
    "e207": ("э207", "э(ая)25-07"),
    "ezhobad": ("э204", "э(ая)25-04"),
    "m104": ("м104", "м(ая)26-04"),
    "m105": ("м105", "м(ая)26-05"),
}
COLUMNS = {"Дата", "Время", "Сектор", "Аудитория", "Цикл", "Дисциплина", "Преподаватели", "Группы"}
ELECTIVE_CYCLE = re.compile(r"^(?:факультатив|фак-вы|дисц(?:иплины)?\.?\s+по\s+выб|дисциплины\s+\d+\s+кредит)")


def csv_rows(paths):
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream, delimiter=";")
            if not COLUMNS.issubset(rows.fieldnames or ()):
                raise ValueError(f"{path}: не найдены колонки экспорта CACS")
            for row in rows:
                if None in row or any(row[column] is None for column in COLUMNS):
                    raise ValueError(f"{path}:{rows.line_num}: неполная строка CSV")
                yield row


def build_snapshot(rows, start, end, *, require_all_groups=True):
    lessons = {key: {} for key in GROUPS}
    rows = [(row, {code.strip().casefold() for code in re.split(r"[,;]", row["Группы"])}) for row in rows]
    all_codes = set().union(*(codes for _, codes in rows))
    statistics = {}
    for key, (_, english) in GROUPS.items():
        prefix, number = english.replace("(ая)", "(матст)").rsplit("-", 1)
        own, half = f"{prefix}-{number}", f"{prefix}-п/пан"
        if own in all_codes:
            statistics[key] = (own, half)
    for row, codes in rows:
        for key, (group, english) in GROUPS.items():
            subgroups = [n for n in (1, 2) if f"{english}-{n}" in codes]
            own, half = statistics.get(key, (None, None))
            own_statistics, half_statistics = own in codes, half in codes
            if not subgroups and group not in codes and not (own_statistics or half_statistics):
                continue
            day = datetime.strptime(row["Дата"].strip(), "%d.%m.%Y").date()
            if not start <= day <= end:
                continue
            time = datetime.strptime(row["Время"].strip(), "%H:%M").strftime("%H:%M")
            room = row["Аудитория"].strip()
            sector = row["Сектор"].strip()
            if room and sector:
                room = f"{sector}-{room}"
            title = " ".join(row["Дисциплина"].split())
            teacher = " ".join(row["Преподаватели"].split())
            elective = ELECTIVE_CYCLE.match(" ".join(row["Цикл"].casefold().split()))
            if not title:
                raise ValueError("У занятия нет названия")
            if max(map(len, (title, teacher, room))) > 240:
                raise ValueError("Слишком длинное поле занятия")
            for subgroup in subgroups or [0]:
                lesson = dict(date=day.isoformat(), time=time, room=room, title=title,
                              teacher=teacher, subgroup=subgroup)
                if own_statistics != half_statistics:
                    lesson["statistics"] = 1 if own_statistics else 2
                if elective and not (subgroups or own_statistics or half_statistics):
                    lesson["elective"] = sha256(title.casefold().encode()).hexdigest()[:16]
                identity = (lesson["date"], time, title, subgroup, lesson.get("statistics", 0), room, teacher)
                previous = lessons[key].get(identity)
                if previous is None or "elective" not in lesson:
                    lessons[key][identity] = lesson
    missing = [GROUPS[key][0] for key, items in lessons.items() if not items]
    if require_all_groups and missing:
        raise ValueError("Нет занятий для групп: " + ", ".join(missing) + ". Проверьте комплект страниц.")
    return {
        "hasElectiveCycles": True,
        "from": start.isoformat(),
        "through": end.isoformat(),
        "groups": {key: [items[item] for item in sorted(items)] for key, items in lessons.items()},
    }


def parse_pages(paths, start, end):
    return build_snapshot(csv_rows(paths), start, end)


def encode_snapshot(snapshot):
    return json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    parser.add_argument("--through", dest="end", type=date.fromisoformat, required=True)
    parser.add_argument("--dry-run", action="store_true", help="проверить файлы без загрузки в Worker")
    parser.add_argument("pages", type=Path, nargs="+")
    args = parser.parse_args()
    if args.start > args.end:
        parser.error("начало периода должно быть раньше окончания")
    try:
        snapshot = parse_pages(args.pages, args.start, args.end)
        for key, rows in snapshot["groups"].items():
            counts = {n: sum(row["subgroup"] == n for row in rows) for n in (0, 1, 2)}
            print(f"{GROUPS[key][0]} — общие пары: {counts[0]}, английский 1: {counts[1]}, английский 2: {counts[2]}")
        if args.dry_run:
            return

        endpoint = os.environ.get("RELAY_URL", "").strip().rstrip("/")
        secret = os.environ.get("BOT_SYNC_SECRET", "").strip()
        if not endpoint.startswith("https://") or not secret:
            raise ValueError("Укажите HTTPS-адрес Worker в RELAY_URL и BOT_SYNC_SECRET в окружении")
        body = encode_snapshot(snapshot)
        request = Request(endpoint + "/api/class-schedule", data=body, method="PUT",
                          headers={"Authorization": f"Bearer {secret}", "Content-Type": "application/json"})
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
        if not result.get("ok"):
            raise ValueError("Worker не подтвердил импорт расписания")
        print("Расписание обновлено." if result["changed"] else "Расписание совпадает с текущим.")
    except HTTPError as exc:
        parser.exit(1, f"Worker отклонил импорт (HTTP {exc.code}).\n")
    except (OSError, URLError, ValueError, csv.Error) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
