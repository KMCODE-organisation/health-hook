#!/usr/bin/env python3
"""Health Hook journal: one JSON line per day (daily totals / averages sent by the app in `days`).

Run by Home Assistant (shell_command, Core container, Python standard library only):
  journal.py [--person <id>] add <payload JSON, base64>        merges payload["days"] into the journal, by date
  journal.py [--person <id>] summary <today YYYY-MM-DD> [since YYYY-MM-DD | -]
      prints a compact summary for the AI summary: only the metrics measured since the previous summary (7 days
      at most; today's partial daily totals wait for the next day), the average of these new values, the 30/90-day
      averages of the days before (baseline) and a fingerprint of the journal (unchanged = no new data).

The journal lives next to this script: /config/health_hook/journal.jsonl (included in Home Assistant backups);
with --person <id> (packages made by generate_ha_package.py --person): journal_<id>.jsonl.
"""
import base64
import hashlib
import json
import os
import re
import sys
from datetime import date, timedelta

JOURNAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "journal.jsonl")


def set_person(person):
    """journal_<person>.jsonl next to this script (one more person on the same Home Assistant)."""
    global JOURNAL
    if not re.fullmatch(r"[a-z][a-z0-9_]*", person):
        sys.exit("--person: lowercase letters, digits and _ only")
    JOURNAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"journal_{person}.jsonl")

# Daily totals (cumulative metrics): today's value is partial
DAILY_TOTALS = {
    "steps", "walking_running_distance", "cycling_distance", "swimming_distance", "flights_climbed", "active_energy",
    "resting_energy", "exercise_time", "stand_time", "swimming_strokes", "time_in_daylight",
    "dietary_energy", "protein", "carbohydrates", "fat", "sugar", "fiber", "sodium", "caffeine", "water",
}

UNITS = {
    "steps": "steps", "walking_running_distance": "km", "cycling_distance": "km", "swimming_distance": "m",
    "flights_climbed": "floors", "active_energy": "kcal", "resting_energy": "kcal", "exercise_time": "min",
    "stand_time": "min", "swimming_strokes": "strokes", "time_in_daylight": "min",
    "heart_rate_avg": "bpm", "heart_rate_min": "bpm", "heart_rate_max": "bpm", "resting_heart_rate": "bpm",
    "walking_heart_rate": "bpm", "heart_rate_recovery": "bpm", "hrv": "ms", "spo2": "%", "respiratory_rate": "/min",
    "vo2max": "mL/kg/min", "blood_pressure_systolic": "mmHg", "blood_pressure_diastolic": "mmHg",
    "blood_glucose": "mg/dL", "sleep": "h", "wrist_temperature": "°C",
    "weight": "kg", "bmi": "kg/m²", "body_fat": "%", "lean_body_mass": "kg", "height": "cm",
    "waist_circumference": "cm", "body_temperature": "°C",
    "walking_speed": "km/h", "step_length": "cm", "walking_asymmetry": "%", "double_support": "%",
    "walking_steadiness": "%", "six_minute_walk": "m", "environmental_audio": "dB", "headphone_audio": "dB",
    "dietary_energy": "kcal", "protein": "g", "carbohydrates": "g", "fat": "g", "sugar": "g", "fiber": "g",
    "sodium": "mg", "caffeine": "mg", "water": "L",
}


def load():
    journal = {}
    try:
        with open(JOURNAL, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    d = json.loads(line)
                    journal[d["date"]] = d
    except FileNotFoundError:
        pass
    return journal


def save(journal):
    tmp = JOURNAL + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for key in sorted(journal):
            f.write(json.dumps(journal[key], ensure_ascii=False, separators=(",", ":")) + "\n")
    os.replace(tmp, JOURNAL)


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def add(b64):
    payload = json.loads(base64.b64decode(b64))
    journal = load()
    merged = 0
    for day in payload.get("days") or []:
        d = day.get("date")
        values = {k: v for k, v in day.items() if k != "date" and is_number(v)}
        if not d or not values:
            continue
        line = journal.get(d, {"date": d})
        line.update(values)          # the most recent sync wins (today gets completed during the day)
        journal[d] = line
        merged += 1
    if merged:
        save(journal)
    print(json.dumps({"merged_days": merged, "journal_days": len(journal)}))


def rnd(v):
    return round(v) if abs(v) >= 100 else round(v, 1)


def summary(today_txt, since_txt):
    """Only the metrics measured since the previous summary: the average of their new values, compared with
    the days before (baseline). A metric without a new measurement is left out, so an old value (e.g. a single
    resting heart rate from days ago) is never presented as the current trend."""
    journal = load()
    today = date.fromisoformat(today_txt)

    # New days: since the previous summary (its day included: it was partial), 7 at most
    start = today - timedelta(days=6)
    if since_txt and since_txt != "-":
        try:
            start = max(start, date.fromisoformat(since_txt[:10]))
        except ValueError:
            pass
    new_days = [(start + timedelta(days=i)).isoformat() for i in range((today - start).days + 1)]

    def baseline(key, n):
        # n days before the new days
        out = []
        for i in range(1, n + 1):
            v = journal.get((start - timedelta(days=i)).isoformat(), {}).get(key)
            if is_number(v):
                out.append(v)
        return out

    order = list(UNITS)
    keys = sorted({k for d in journal.values() for k in d if k != "date"},
                  key=lambda k: order.index(k) if k in order else len(order))
    metrics = {}
    for key in keys:
        # today's daily total is partial: counted the next time, once the day is complete
        days = [d for d in new_days if not (key in DAILY_TOTALS and d == today_txt)]
        new = [journal.get(d, {}).get(key) for d in days]
        new = [v for v in new if is_number(v)]
        if not new:
            continue
        m = {"unit": UNITS.get(key, ""), "new_avg": rnd(sum(new) / len(new)), "new_days": len(new)}
        for n in (30, 90):
            v = baseline(key, n)
            if v:
                m[f"baseline_avg{n}"] = rnd(sum(v) / len(v))
                m[f"baseline_days{n}"] = len(v)
        metrics[key] = m

    dates = sorted(journal)
    fingerprint = hashlib.sha1("".join(json.dumps(journal[d], sort_keys=True) for d in dates).encode()).hexdigest()[:16]
    print(json.dumps({
        "fingerprint": fingerprint,
        "today": today.isoformat(),
        "new_since": start.isoformat(),
        "metrics": metrics,
    }, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--person"] and len(args) >= 2:
        set_person(args[1])
        args = args[2:]
    action = args[0] if args else ""
    if action == "add" and len(args) == 2:
        add(args[1])
    elif action == "summary" and len(args) >= 2:
        summary(args[1], args[2] if len(args) > 2 else "-")
    else:
        sys.exit("usage: journal.py [--person <id>] add <base64> | summary <YYYY-MM-DD> [since]")
