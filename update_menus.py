"""Shrinks the big Rutgers dining feed into small text files for the dorm display."""
import datetime as dt
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request
from zoneinfo import ZoneInfo

API = os.environ.get("MENU_API", "https://rutgers.api.nutrislice.com/menu/api/weeks/school")
DAYS = 3  # today and the next two, so one failed update doesn't matter

HALLS = {"atrium": 71385, "busch": 62286, "livingston": 68757, "neilson": 65291}
MEALS = [("Breakfast", 32934), ("Lunch", 33316), ("Dinner", 33318), ("Late Night", 33385)]

# ---------- YOUR FAVORITES: edit these ----------
# Each line is (hall, pattern). None means any hall.
FAVORITES = [
    (None, r"\btso\b"),                 # General Tso
    (None, r"\bfried rice\b"),
    (None, r"\bthai\b.*\bcurry\b|\bcurry\b.*\bthai\b"),
    (None, r"\b(red|green|yellow|panang|massaman|coconut)\b.*\bcurry\b"),
    ("busch", r"\bvanilla\b.*\bice cream\b|\bice cream\b.*\bvanilla\b"),
]
# Stations with these words in their name go near the top.
TOP_STATIONS = r"noodle|asian|wok|stir|sushi|ramen|pho\b|thai|chinese|korean|japanese|indian|curry|teriyaki"
# These go last.
LAST_STATIONS = r"soup|salad|condiment|dressing|deli|bread|cereal|beverage|fruit"


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "rutgers-dorm-display (personal project)"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=120) as reply:
                return json.load(reply)
        except Exception as error:
            if attempt == 2:
                raise
            print(f"  retrying after: {error}")
            time.sleep(10)


def clean(text):
    """Plain letters only (the screen's font has no accents), in Title Case."""
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u2013", "-")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"\s+", " ", text).strip()
    small = {"and", "with", "of", "in", "on", "the", "a", "or", "w/"}
    words = text.lower().split(" ")
    words = [w if i and w in small else re.sub(r"[a-z]", lambda m: m.group().upper(), w, count=1)
             for i, w in enumerate(words)]
    return " ".join(words)[:60]


def is_favorite(hall, name):
    return any((only is None or only == hall) and re.search(p, name, re.I) for only, p in FAVORITES)


def stations_for(hall, day):
    stations, current = {}, "Menu"
    # A day can hold several menus, each numbered from zero, so keep them apart.
    menus = {str(k): (v or {}).get("position") or 0 for k, v in (day.get("menu_info") or {}).items()}

    def place(item):
        return menus.get(str(item.get("menu_id")), 0), item.get("position") or 0

    for item in sorted(day.get("menu_items") or [], key=place):
        if item.get("is_section_title") or item.get("is_station_header"):
            current = clean(item.get("text") or "") or "Menu"
            continue
        food = item.get("food") or {}
        name = clean(food.get("name") or "")
        if not name:
            continue
        icons = ((food.get("icons") or {}).get("food_icons")) or []
        vegan = any(icon.get("slug") == "vegan" for icon in icons)
        entry = (is_favorite(hall, name), vegan, name)
        items = stations.setdefault(current, [])
        if entry not in items:
            items.append(entry)

    def order(pair):
        name, items = pair
        if any(i[0] for i in items):
            return 0
        if re.search(TOP_STATIONS, name, re.I):
            return 1
        return 3 if re.search(LAST_STATIONS, name, re.I) else 2

    # Favorites first inside each station too. sorted() keeps everything else in place.
    return [(n, sorted(i, key=lambda e: not e[0])) for n, i in sorted(stations.items(), key=order)]


def main():
    today = dt.datetime.now(ZoneInfo("America/New_York")).date()
    if os.environ.get("MENU_TODAY"):
        today = dt.date.fromisoformat(os.environ["MENU_TODAY"])
    wanted = [today + dt.timedelta(days=n) for n in range(DAYS)]
    os.makedirs("menus", exist_ok=True)
    failures = 0

    for hall, school in HALLS.items():
        print(hall)
        found, ok = {}, True  # found[date][meal] = stations
        for meal, menu_type in MEALS:
            seen = {}
            try:
                for date in wanted:
                    if date.isoformat() not in seen:
                        week = fetch(f"{API}/{school}/menu-type/{menu_type}/{date:%Y/%m/%d}?format=json")
                        seen.update({d["date"]: d for d in week.get("days", [])})
                        seen.setdefault(date.isoformat(), {})
                        time.sleep(1)
            except Exception as error:
                print(f"  {meal} failed: {error}")
                ok = False
                break
            for date in wanted:
                stations = stations_for(hall, seen[date.isoformat()])
                if stations:
                    found.setdefault(date.isoformat(), {})[meal] = stations
        if not ok:
            failures += 1  # keep the old file rather than a half-finished one
            continue

        lines = []
        for date in wanted:
            for meal, stations in found.get(date.isoformat(), {}).items():
                lines.append(f"M{date.isoformat()} {meal}")
                for station, items in stations:
                    lines.append(f"S{station}")
                    lines += [f"I{'*' if fav else '-'}{'v' if vegan else '-'}{name}" for fav, vegan, name in items]
        lines.append("E")  # marks a complete file
        with open(f"menus/{hall}.txt", "w") as out:
            out.write("\n".join(lines) + "\n")
        print(f"  saved {len(lines)} lines")

    if failures == len(HALLS):
        sys.exit("Nothing could be downloaded")


if __name__ == "__main__":
    main()
