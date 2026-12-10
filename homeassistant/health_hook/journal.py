#!/usr/bin/env python3
"""Health Hook journal: one JSON line per day (daily totals / averages sent by the app in `days`), plus the latest
sample of each "latest value" metric with its time (`latest`).

Run by Home Assistant (shell_command, Core container, Python standard library only):
  journal.py [--person <id>] add <payload JSON, base64>        merges payload["days"] into the journal, by date,
      and payload["latest"] ({metric: [value, ISO time]}) into the latest samples
  journal.py [--person <id>] summary <today YYYY-MM-DD> [since]
      prints a compact summary for the AI summary: for each metric, its latest measurement if it is from the last
      24 hours (older: left out), compared with the 7/30/90-day averages of the days before, and a fingerprint of
      the data (unchanged = no new data). `since` (previous summary) is accepted and ignored.

The files live next to this script: /config/health_hook/journal.jsonl and latest.json (included in Home Assistant
backups); with --person <id> (packages made by generate_ha_package.py --person): journal_<id>.jsonl, latest_<id>.json.
"""
import base64
import hashlib
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
JOURNAL = os.path.join(HERE, "journal.jsonl")
LATEST = os.path.join(HERE, "latest.json")

# A measurement is part of the summary when it is at most this old
MAX_AGE = timedelta(hours=24)

# A baseline (average of the n days before) is given only with at least this many measured days
MIN_DAYS = {7: 4, 30: 10, 90: 20}


def set_person(person):
    """journal_<person>.jsonl and latest_<person>.json next to this script (one more person on the same HA)."""
    global JOURNAL, LATEST
    if not re.fullmatch(r"[a-z][a-z0-9_]*", person):
        sys.exit("--person: lowercase letters, digits and _ only")
    JOURNAL = os.path.join(HERE, f"journal_{person}.jsonl")
    LATEST = os.path.join(HERE, f"latest_{person}.json")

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


def load_latest():
    try:
        with open(LATEST, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def save_latest(latest):
    tmp = LATEST + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(latest, f, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    os.replace(tmp, LATEST)


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def parse_time(text):
    """ISO 8601 time from the app (UTC, `Z`), as an aware datetime; None if unreadable."""
    try:
        t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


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

    # Latest samples: kept per metric, only replaced by a more recent one
    latest = load_latest()
    updated = 0
    for key, sample in (payload.get("latest") or {}).items():
        if not isinstance(sample, list) or len(sample) != 2 or not is_number(sample[0]):
            continue
        at = parse_time(sample[1])
        if at is None:
            continue
        old = parse_time((latest.get(key) or {}).get("at"))
        if old is None or at >= old:
            latest[key] = {"value": sample[0], "at": at.isoformat()}
            updated += 1
    if updated:
        save_latest(latest)
    print(json.dumps({"merged_days": merged, "journal_days": len(journal), "latest_updated": updated}))


def rnd(v):
    return round(v) if abs(v) >= 100 else round(v, 1)


def summary(today_txt, since_txt="-", now=None):
    """For each metric, its latest measurement from the last 24 hours, compared with the days before. A metric
    without a measurement in the last 24 hours is left out, so an old value (e.g. a single resting heart rate from
    days ago) is never presented as the current state, and a second refresh does not lose last night's sleep.

    - metrics with a sample time (`latest`, sent by the app for "latest value" metrics): the latest sample,
      if at most 24 hours old;
    - otherwise, from the daily journal: daily totals (steps, energy…) → yesterday's complete day, plus today's
      total so far (`today_so_far`, partial: today's activity counts too); sleep → the night ending today; daily
      averages (heart rate…) → today so far.

    Baselines with too few measured days (MIN_DAYS) are left out: comparing with 3 days is noise."""
    journal = load()
    latest = load_latest()
    today = date.fromisoformat(today_txt)
    now = now or datetime.now(timezone.utc)

    def day_value(d, key):
        v = journal.get(d.isoformat(), {}).get(key)
        return v if is_number(v) else None

    def baseline(key, ref, n):
        # the n days before the measurement's day
        out = [day_value(ref - timedelta(days=i), key) for i in range(1, n + 1)]
        return [v for v in out if v is not None]

    order = list(UNITS)
    keys = {k for d in journal.values() for k in d if k != "date"} | {k for k in latest if k in UNITS}
    keys = sorted(keys, key=lambda k: order.index(k) if k in order else len(order))
    metrics = {}
    for key in keys:
        so_far = None
        sample = latest.get(key) or {}
        at = parse_time(sample.get("at")) if key in UNITS else None
        if at is not None and is_number(sample.get("value")):
            age = now - at
            if age > MAX_AGE or age < -timedelta(hours=1):
                continue
            value, ref = sample["value"], today
            hours = max(age.total_seconds() / 3600, 0)
            measured = f"{hours:.0f} h ago" if hours >= 1 else "less than 1 h ago"
        elif key in DAILY_TOTALS:
            ref = today - timedelta(days=1)
            value, measured = day_value(ref, key), "yesterday (complete day)"
            so_far = day_value(today, key)
        elif key == "sleep":
            ref = today
            value, measured = day_value(ref, key), "last night"
        else:
            ref = today
            value, measured = day_value(ref, key), "today so far (daily average)"
        today_so_far = so_far
        if value is None and today_so_far is None:
            continue
        m = {"unit": UNITS.get(key, ""), "value": None if value is None else rnd(value), "measured": measured}
        if today_so_far is not None:
            m["today_so_far"] = rnd(today_so_far)
        for n in (7, 30, 90):
            v = baseline(key, ref, n)
            if len(v) >= MIN_DAYS[n]:
                m[f"baseline_avg{n}"] = rnd(sum(v) / len(v))
                m[f"baseline_days{n}"] = len(v)
        metrics[key] = m

    dates = sorted(journal)
    data = "".join(json.dumps(journal[d], sort_keys=True) for d in dates) + json.dumps(latest, sort_keys=True)
    fingerprint = hashlib.sha1(data.encode()).hexdigest()[:16]
    print(json.dumps({
        "fingerprint": fingerprint,
        "today": today.isoformat(),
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
