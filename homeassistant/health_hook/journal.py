#!/usr/bin/env python3
"""Health Hook journal: one JSON line per day (daily totals / averages sent by the app in `days`), plus the latest
sample of each "latest value" metric with its time (`latest`).

Run by Home Assistant (shell_command, Core container, Python standard library only):
  journal.py [--person <id>] add <payload JSON, base64>        merges payload["days"] into the journal, by date,
      payload["latest"] ({metric: [value, ISO time]}) into the latest samples, and saves payload["settings"]
      (goals and summary times set in the app)
  journal.py [--person <id>] summary <today YYYY-MM-DD> [morning|evening|manual]
      prints the input of the AI summary (see summary()): the last 14 days, the usual range of each metric,
      recent measurements, what stands out, goals, and a fingerprint of the data (unchanged = no new data).

The files live next to this script: /config/health_hook/journal.jsonl, latest.json and settings.json (included in
Home Assistant backups); with --person <id> (packages made by generate_ha_package.py --person): journal_<id>.jsonl,
latest_<id>.json, settings_<id>.json.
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
SETTINGS = os.path.join(HERE, "settings.json")

# A measurement is part of the summary when it is at most this old
MAX_AGE = timedelta(hours=24)

# An average over the n days before is given only with at least this many measured days
MIN_DAYS = {7: 4, 30: 10}
# Usual range: over this many days before today, with at least MIN_USUAL measured days
USUAL_DAYS = 90
MIN_USUAL = 20
# Days shown day by day in the summary input (today included)
DAYS_SHOWN = 14
MODES = ("morning", "evening", "manual")


def set_person(person):
    """journal_<person>.jsonl, latest_<person>.json and settings_<person>.json next to this script (one more
    person on the same HA)."""
    global JOURNAL, LATEST, SETTINGS
    if not re.fullmatch(r"[a-z][a-z0-9_]*", person):
        sys.exit("--person: lowercase letters, digits and _ only")
    JOURNAL = os.path.join(HERE, f"journal_{person}.jsonl")
    LATEST = os.path.join(HERE, f"latest_{person}.json")
    SETTINGS = os.path.join(HERE, f"settings_{person}.json")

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


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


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

    # Goals and summary times set in the app (replaced as a whole: a goal turned off disappears)
    settings = payload.get("settings")
    if isinstance(settings, dict):
        tmp = SETTINGS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, sort_keys=True)
        os.replace(tmp, SETTINGS)
    print(json.dumps({"merged_days": merged, "journal_days": len(journal), "latest_updated": updated}))


def rnd(v):
    return round(v) if abs(v) >= 100 else round(v, 1)


def percentile(values, q):
    """q-th percentile (0-100) of a non-empty list, linear interpolation."""
    v = sorted(values)
    i = (len(v) - 1) * q / 100
    lo = int(i)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (i - lo)


def summary(today_txt, mode="manual", now=None):
    """Input of the AI summary: the figures already worked out, so the model interprets instead of calculating.

    - `days`: the last DAYS_SHOWN days, day by day (today is partial: `today_partial`);
    - `usual`: for each metric, the person's usual range over the USUAL_DAYS days before today (median, 10th and
      90th percentiles, 7- and 30-day averages), only with at least MIN_USUAL measured days;
    - `latest`: "latest value" metrics measured in the last 24 hours (older: left out, never the current state);
    - `notable`: what is outside the usual range (yesterday's complete day, last night, a recent measurement), and
      runs of 3 days or more in a row outside it;
    - `goals` (set in the app): goal, yesterday, today so far, days met out of the last 7.
    `mode`: morning (yesterday and last night), evening (today so far), manual."""
    journal = load()
    latest = load_latest()
    goals = (load_settings().get("goals") or {})
    today = date.fromisoformat(today_txt)
    now = now or datetime.now(timezone.utc)
    yesterday = today - timedelta(days=1)

    def day_value(d, key):
        v = journal.get(d.isoformat(), {}).get(key)
        return v if is_number(v) else None

    order = list(UNITS)
    keys = {k for d in journal.values() for k in d if k != "date" and k in UNITS} | {k for k in latest if k in UNITS}
    keys = sorted(keys, key=order.index)

    # Day by day: only metrics with at least one value in the period
    shown = [today - timedelta(days=i) for i in range(DAYS_SHOWN - 1, -1, -1)]
    days = []
    for d in shown:
        line = {"date": d.isoformat()}
        for key in keys:
            v = day_value(d, key)
            if v is not None:
                line[key] = rnd(v)
        if d == today:
            line["today_partial"] = True
        days.append(line)

    # Usual range: the days before today (today's totals are partial)
    usual = {}
    for key in keys:
        past = [day_value(today - timedelta(days=i), key) for i in range(1, USUAL_DAYS + 1)]
        past = [v for v in past if v is not None]
        if len(past) < MIN_USUAL:
            continue
        u = {"unit": UNITS[key], "median": rnd(percentile(past, 50)), "low": rnd(percentile(past, 10)),
             "high": rnd(percentile(past, 90)), "days": len(past)}
        for n in (7, 30):
            v = [day_value(today - timedelta(days=i), key) for i in range(1, n + 1)]
            v = [x for x in v if x is not None]
            if len(v) >= MIN_DAYS[n]:
                u[f"avg{n}"] = rnd(sum(v) / len(v))
        usual[key] = u

    # Latest samples of the last 24 hours
    recent = {}
    for key in keys:
        sample = latest.get(key) or {}
        at = parse_time(sample.get("at"))
        if at is None or not is_number(sample.get("value")):
            continue
        age = now - at
        if age > MAX_AGE or age < -timedelta(hours=1):
            continue
        hours = max(age.total_seconds() / 3600, 0)
        recent[key] = {"value": rnd(sample["value"]),
                       "measured": f"{hours:.0f} h ago" if hours >= 1 else "less than 1 h ago"}

    def position(key, v):
        u = usual.get(key)
        if u is None or v is None:
            return None
        if v < u["low"]:
            return "below usual range"
        if v > u["high"]:
            return "above usual range"
        return None

    notable = []
    for key in keys:
        if key in DAILY_TOTALS:
            what, v = "yesterday (complete day)", day_value(yesterday, key)
        elif key == "sleep":
            what, v = "last night", day_value(today, key)
        elif key in recent:
            what, v = f"measured {recent[key]['measured']}", recent[key]["value"]
        else:
            continue
        p = position(key, v)
        if p:
            notable.append({"metric": key, "when": what, "value": rnd(v), "unit": UNITS[key], "is": p})
        # Runs: complete days in a row (from yesterday back; last night included for sleep) outside the range
        first = today if key == "sleep" else yesterday
        for side in ("below usual range", "above usual range"):
            run_days = 0
            d = first
            while position(key, day_value(d, key)) == side:
                run_days += 1
                d -= timedelta(days=1)
            if run_days >= 3:
                notable.append({"metric": key, "run": f"{run_days} days in a row {side}"})

    goal_progress = {}
    for key, goal in goals.items():
        if key not in UNITS or not is_number(goal):
            continue
        g = {"goal": goal, "unit": UNITS[key]}
        if key == "sleep":
            g["last_night"] = day_value(today, key)
            nights = [day_value(today - timedelta(days=i), key) for i in range(0, 7)]
        else:
            g["yesterday"] = day_value(yesterday, key)
            g["today_so_far"] = day_value(today, key)
            nights = [day_value(yesterday - timedelta(days=i), key) for i in range(0, 7)]
        measured = [v for v in nights if v is not None]
        g["met_last_7"] = f"{sum(v >= goal for v in measured)} of {len(measured)} measured days"
        goal_progress[key] = {k: (rnd(v) if is_number(v) else v) for k, v in g.items() if v is not None}

    dates = sorted(journal)
    data = ("".join(json.dumps(journal[d], sort_keys=True) for d in dates) + json.dumps(latest, sort_keys=True)
            + json.dumps(goals, sort_keys=True))
    fingerprint = hashlib.sha1(data.encode()).hexdigest()[:16]
    out = {"fingerprint": fingerprint, "today": today.isoformat(), "mode": mode, "days": days, "usual": usual,
           "latest": recent, "notable": notable}
    if goal_progress:
        out["goals"] = goal_progress
    print(json.dumps(out, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--person"] and len(args) >= 2:
        set_person(args[1])
        args = args[2:]
    action = args[0] if args else ""
    if action == "add" and len(args) == 2:
        add(args[1])
    elif action == "summary" and len(args) >= 2:
        # older packages pass the previous summary's date (or -) instead of a mode: ignored
        mode = args[2] if len(args) > 2 and args[2] in MODES else "manual"
        summary(args[1], mode)
    else:
        sys.exit("usage: journal.py [--person <id>] add <base64> | summary <YYYY-MM-DD> [morning|evening|manual]")
