#!/usr/bin/env python3
"""Generates homeassistant/packages/health_hook.yaml (one template sensor per metric of the app).

Keep METRICS in sync with HealthHook/Catalog.swift (checked by tools/check.py).
Run: python3 tools/generate_ha_package.py          (writes the package)
     python3 tools/generate_ha_package.py --check  (fails if the committed package is out of date)
     python3 tools/generate_ha_package.py --person <id> [--name <Name>]
         packages for one more person on the same Home Assistant (another iPhone): everything gets its own
         identifiers (webhook secret, sensors, events, journal, AI summary), written to build/<id>/.
"""
import re
import sys
import unicodedata
from pathlib import Path

TOTAL, LATEST, SLEEP, DAY_AVG = "total", "latest", "sleep", "day_avg"

# (key, name, unit, device_class, icon, kind, decimals)
# No device_class "energy"/"volume": incompatible with state_class "measurement".
METRICS = [
    ("steps", "Steps", "steps", None, "mdi:shoe-print", TOTAL, 0),
    ("walking_running_distance", "Walking + running distance", "km", "distance", "mdi:map-marker-distance", TOTAL, 2),
    ("cycling_distance", "Cycling distance", "km", "distance", "mdi:bike", TOTAL, 2),
    ("swimming_distance", "Swimming distance", "m", "distance", "mdi:swim", TOTAL, 0),
    ("flights_climbed", "Flights climbed", "floors", None, "mdi:stairs-up", TOTAL, 0),
    ("active_energy", "Active energy", "kcal", None, "mdi:fire", TOTAL, 0),
    ("resting_energy", "Resting energy", "kcal", None, "mdi:fire-circle", TOTAL, 0),
    ("exercise_time", "Exercise time", "min", "duration", "mdi:run", TOTAL, 0),
    ("stand_time", "Stand time", "min", "duration", "mdi:human-handsup", TOTAL, 0),
    ("swimming_strokes", "Swimming strokes", "strokes", None, "mdi:swim", TOTAL, 0),
    ("time_in_daylight", "Time in daylight", "min", "duration", "mdi:white-balance-sunny", TOTAL, 0),
    ("heart_rate", "Heart rate", "bpm", None, "mdi:heart-pulse", LATEST, 0),
    ("heart_rate_avg", "Heart rate today", "bpm", None, "mdi:heart-pulse", DAY_AVG, 0),
    ("resting_heart_rate", "Resting heart rate", "bpm", None, "mdi:heart", LATEST, 0),
    ("walking_heart_rate", "Walking heart rate", "bpm", None, "mdi:heart-cog", LATEST, 0),
    ("heart_rate_recovery", "Heart rate recovery", "bpm", None, "mdi:heart-minus", LATEST, 0),
    ("hrv", "Heart rate variability", "ms", None, "mdi:heart-flash", LATEST, 0),
    ("spo2", "Blood oxygen", "%", None, "mdi:water-percent", LATEST, 0),
    ("respiratory_rate", "Respiratory rate", "breaths/min", None, "mdi:lungs", LATEST, 1),
    ("vo2max", "VO2 max", "mL/kg/min", None, "mdi:run-fast", LATEST, 1),
    ("blood_pressure_systolic", "Blood pressure systolic", "mmHg", None, "mdi:gauge", LATEST, 0),
    ("blood_pressure_diastolic", "Blood pressure diastolic", "mmHg", None, "mdi:gauge-low", LATEST, 0),
    ("blood_glucose", "Blood glucose", "mg/dL", None, "mdi:diabetes", LATEST, 0),
    ("sleep", "Sleep", "h", "duration", "mdi:sleep", SLEEP, 1),
    ("wrist_temperature", "Wrist temperature", "°C", "temperature", "mdi:thermometer", LATEST, 2),
    ("weight", "Weight", "kg", "weight", "mdi:scale-bathroom", LATEST, 1),
    ("bmi", "Body mass index", "kg/m²", None, "mdi:human", LATEST, 1),
    ("body_fat", "Body fat", "%", None, "mdi:percent", LATEST, 1),
    ("lean_body_mass", "Lean body mass", "kg", "weight", "mdi:arm-flex", LATEST, 1),
    ("height", "Height", "cm", "distance", "mdi:human-male-height", LATEST, 0),
    ("waist_circumference", "Waist circumference", "cm", "distance", "mdi:tape-measure", LATEST, 1),
    ("body_temperature", "Body temperature", "°C", "temperature", "mdi:thermometer", LATEST, 1),
    ("walking_speed", "Walking speed", "km/h", "speed", "mdi:walk", LATEST, 1),
    ("step_length", "Step length", "cm", "distance", "mdi:ruler", LATEST, 0),
    ("walking_asymmetry", "Walking asymmetry", "%", None, "mdi:scale-unbalanced", LATEST, 0),
    ("double_support", "Double support time", "%", None, "mdi:shoe-print", LATEST, 0),
    ("walking_steadiness", "Walking steadiness", "%", None, "mdi:human-cane", LATEST, 0),
    ("six_minute_walk", "Six-minute walk", "m", "distance", "mdi:walk", LATEST, 0),
    ("environmental_audio", "Environmental sound level", "dB", "sound_pressure", "mdi:volume-high", LATEST, 1),
    ("headphone_audio", "Headphone audio level", "dB", "sound_pressure", "mdi:headphones", LATEST, 1),
    ("dietary_energy", "Dietary energy", "kcal", None, "mdi:food-apple", TOTAL, 0),
    ("protein", "Protein", "g", "weight", "mdi:food-steak", TOTAL, 0),
    ("carbohydrates", "Carbohydrates", "g", "weight", "mdi:bread-slice", TOTAL, 0),
    ("fat", "Total fat", "g", "weight", "mdi:oil", TOTAL, 0),
    ("sugar", "Sugar", "g", "weight", "mdi:cube-outline", TOTAL, 0),
    ("fiber", "Fiber", "g", "weight", "mdi:leaf", TOTAL, 0),
    ("sodium", "Sodium", "mg", "weight", "mdi:shaker-outline", TOTAL, 0),
    ("caffeine", "Caffeine", "mg", "weight", "mdi:coffee", TOTAL, 0),
    ("water", "Water", "L", None, "mdi:cup-water", TOTAL, 2),
]

P = "{% set p = trigger.event.data.data if trigger.event.data.data is mapping else {} %}"

HEADER = """\
# Health Hook — Home Assistant package
# GENERATED by tools/generate_ha_package.py — edit the generator, not this file.
#
# Setup (see README):
#   1. configuration.yaml:   homeassistant:
#                              packages: !include_dir_named packages
#   2. secrets.yaml:         health_hook_webhook_id: <a long random string, e.g. from `openssl rand -hex 24`>
#   3. Copy this file to /config/packages/health_hook.yaml
#      and homeassistant/health_hook/journal.py to /config/health_hook/journal.py (daily journal, optional).
#   4. Replace notify.notify with your phone's notify action (e.g. notify.mobile_app_my_iphone), restart Home Assistant.
#   5. Configure the app: run the script "Health Hook — send the setup link" (Settings → Automations & scenes →
#      Scripts) and tap the notification on the iPhone; or paste https://<your Home Assistant URL>/api/webhook/<id>
#      in the app.
#
# Payload rules: key absent (metric not selected in the app) = sensor keeps its value; null (selected, no data)
# = 0 for daily totals, unknown otherwise. Attribute `measured_at` = date of the latest sample.

automation:
  - id: health_hook_receive
    alias: Health Hook — receive
    description: >-
      Receives the Health Hook webhook: updates the sensors (event health_hook_received, not for history imports),
      merges the daily values into /config/health_hook/journal.jsonl, then fires health_hook_synced (journal up to
      date, not for history imports) and, after a pull-to-refresh in the app, health_hook_manual_sync (both used by
      the optional AI summary package).
    mode: queued
    max: 30
    triggers:
      - trigger: webhook
        webhook_id: !secret health_hook_webhook_id
        allowed_methods: [POST]
        local_only: false
    actions:
      - variables:
          payload: "{{ trigger.json if trigger.json is mapping else {} }}"
          source: "{{ payload.get('source', '') }}"
      - if: "{{ source != 'history' }}"
        then:
          - event: health_hook_received
            event_data:
              data: >-
                {% set ns = namespace(x={}) %}{% for k, v in payload.items() if k != 'days' %}{% set ns.x = dict(ns.x, **{k: v}) %}{% endfor %}{{ ns.x }}
      - if: "{{ payload.get('days') | default([], true) | count > 0 }}"
        then:
          - action: shell_command.health_hook_journal
            data:
              # days + latest sample of each "latest value" metric with its time (`dates`): {metric: [value, time]}
              # + goals and summary times set in the app (`settings`)
              b64: >-
                {% set ns = namespace(x={}) %}{% for k, t in (payload.get('dates') or {}).items() if payload.get(k) is number %}{% set ns.x = dict(ns.x, **{k: [payload.get(k), t]}) %}{% endfor %}{% set out = {'days': payload.days, 'latest': ns.x} %}{% if payload.get('settings') is mapping %}{% set out = dict(out, settings=payload.settings) %}{% endif %}{{ out | to_json | base64_encode }}
            continue_on_error: true
      - if: "{{ source != 'history' }}"
        then:
          - event: health_hook_synced
            event_data:
              source: "{{ source }}"
      - if: "{{ source == 'manual' }}"
        then:
          - event: health_hook_manual_sync

  - id: health_hook_app_expiration
    alias: Health Hook — app expiring
    description: >-
      Reminder the day before (and when) the app's signing profile expires (free Apple account: 7 days).
      Change notify.notify to your phone's notify action.
    mode: single
    triggers:
      - trigger: time
        at:
          - entity_id: sensor.health_hook_app_expiration
            offset: "-24:00:00"
        id: day_before
      - trigger: time
        at: sensor.health_hook_app_expiration
        id: expired
    actions:
      - action: notify.notify
        data:
          title: Health Hook
          message: >-
            {% if trigger.id == 'day_before' %}The app expires tomorrow at {{ as_timestamp(states('sensor.health_hook_app_expiration')) | timestamp_custom('%H:%M') }}: reinstall it from Xcode (or let tools/reinstall.sh do it). Already reinstalled? Pull down in the app to update the date.{% else %}The app has expired: it no longer opens or sends data until it is reinstalled from Xcode.{% endif %}

script:
  health_hook_setup_link:
    alias: Health Hook — send the setup link
    description: >-
      Sends a notification that configures the app in one tap (it asks for confirmation before saving the URL).
      Change notify.notify to your phone's notify action.
    icon: mdi:link-variant
    fields:
      home_assistant_url:
        name: Home Assistant URL
        description: >-
          The HTTPS address the iPhone uses to reach Home Assistant from anywhere (iOS refuses http://),
          without /api/…
        required: true
        example: https://example.ui.nabu.casa
        selector:
          text:
            type: url
    sequence:
      - variables:
          webhook_id: !secret health_hook_webhook_id
          webhook_url: "{{ (home_assistant_url | trim | regex_replace('/+$', '')) ~ '/api/webhook/' ~ webhook_id }}"
      - action: notify.notify
        data:
          title: Health Hook
          message: Tap to connect the Health Hook app to this Home Assistant.
          data:
            url: "healthhook://config?url={{ webhook_url | urlencode }}"

shell_command:
  health_hook_journal: "python3 /config/health_hook/journal.py add {{ b64 }}"
  health_hook_journal_summary: "python3 /config/health_hook/journal.py summary {{ today }} {{ mode }}"

template:
  - triggers:
      - trigger: event
        event_type: health_hook_received
    sensor:
"""


def sensor(key, name, unit, dc, icon, kind, dec):
    r = "round(0) | int" if dec == 0 else f"round({dec})"
    null = "0" if kind == TOTAL else "{{ none }}"
    keep = "{% if this.state | is_number %}{{ this.state }}{% else %}{{ none }}{% endif %}"
    lines = [
        f"      - name: Health Hook {name}",
        f"        unique_id: health_hook_{key}",
        f"        unit_of_measurement: \"{unit}\"",
    ]
    if dc:
        lines.append(f"        device_class: {dc}")
    lines += [
        "        state_class: measurement",
        f"        icon: {icon}",
        "        state: >-",
        f"          {P}{{% set v = p.get('{key}') %}}",
        f"          {{% if '{key}' not in p %}}{keep}"
        f"{{% elif v is not none and v | is_number %}}{{{{ v | float | {r} }}}}{{% else %}}{null}{{% endif %}}",
    ]
    attrs = []
    if kind == LATEST:
        attrs.append(("measured_at", f"(p.get('dates') or {{}}).get('{key}')", key))
    if kind == DAY_AVG:
        attrs += [("min", "p.get('heart_rate_min')", "heart_rate_min"), ("max", "p.get('heart_rate_max')", "heart_rate_max")]
    if attrs:
        lines.append("        attributes:")
        for a, expr, k in attrs:
            lines.append(f"          {a}: >-\n            {P}{{{{ {expr} if '{k}' in p else this.attributes.get('{a}') }}}}")
    return "\n".join(lines)


FOOTER = f"""
      - name: Health Hook last sync
        unique_id: health_hook_last_sync
        device_class: timestamp
        icon: mdi:cellphone-arrow-down
        state: "{{{{ now().isoformat() }}}}"
        attributes:
          # Last payload without `days` (debugging)
          payload: "{{{{ trigger.event.data.data }}}}"
      - name: Health Hook settings
        unique_id: health_hook_settings
        icon: mdi:cog
        # Goals and AI summary times set in the app (state: when they were last received)
        state: >-
          {P}{{% if p.get('settings') is mapping %}}{{{{ now().isoformat() }}}}{{% else %}}{{{{ this.state }}}}{{% endif %}}
        attributes:
          goals: >-
            {P}{{{{ p.settings.get('goals') or {{}} if p.get('settings') is mapping else this.attributes.get('goals', {{}}) }}}}
          summary: >-
            {P}{{{{ p.settings.get('summary') or {{}} if p.get('settings') is mapping else this.attributes.get('summary', {{}}) }}}}
      - name: Health Hook app expiration
        unique_id: health_hook_app_expiration
        device_class: timestamp
        icon: mdi:timer-sand
        state: >-
          {P}
          {{% if p.get('expires_at') %}}{{{{ p.expires_at }}}}{{% elif this.state not in ['unknown', 'unavailable', '', none] %}}{{{{ this.state }}}}{{% else %}}{{{{ none }}}}{{% endif %}}
"""

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "homeassistant" / "packages" / "health_hook.yaml"
SUMMARY = ROOT / "homeassistant" / "packages" / "health_hook_summary.yaml"


def render():
    return HEADER + "\n".join(sensor(*m) for m in METRICS) + "\n" + FOOTER


def slugify(text):
    """Home Assistant's entity id rule (close enough for names): ascii, lowercase, `_` between words."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def personalize(text, person, name):
    """A package (main or AI summary) for one more person: every `health_hook_…` identifier (secret, automation,
    script, event, shell command, sensor) becomes `health_hook_<person>_…`, names and titles get the person's name,
    the journal script gets `--person` (journal_<person>.jsonl). Paths (/config/health_hook/) are unchanged."""
    text = re.sub(r"\bhealth_hook_(?=[a-z])", f"health_hook_{person}_", text)
    text = text.replace("journal.py add", f"journal.py --person {person} add")
    text = text.replace("journal.py summary", f"journal.py --person {person} summary")
    text = text.replace("journal.jsonl", f"journal_{person}.jsonl")
    text = re.sub(r"\bhealth_hook\.yaml", f"health_hook_{person}.yaml", text)
    text = re.sub(r"^(\s*(?:- )?(?:name|alias|title): )Health Hook\b", rf"\g<1>Health Hook {name}", text, flags=re.M)
    first, rest = text.split("\n", 1)
    return f"{first} — {name} (generated with --person {person})\n{rest}"


def write_person(person, name):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", person):
        sys.exit("--person: lowercase letters, digits and _ only (e.g. alex)")
    name = name or person.replace("_", " ").title()
    if slugify(name) != person:
        sys.exit(f"--name {name!r} must give the entity ids of --person (it gives {slugify(name)!r})")
    out = ROOT / "build" / person
    out.mkdir(parents=True, exist_ok=True)
    for src, dst in ((render(), f"health_hook_{person}.yaml"),
                     (SUMMARY.read_text(encoding="utf-8"), f"health_hook_{person}_summary.yaml")):
        (out / dst).write_text(personalize(src, person, name), encoding="utf-8")
    print(f"{out}/: health_hook_{person}.yaml, health_hook_{person}_summary.yaml (optional AI summary)\n"
          f"secrets.yaml: health_hook_{person}_webhook_id; sensors: sensor.health_hook_{person}_…; "
          f"journal: /config/health_hook/journal_{person}.jsonl")


def arg(flag):
    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv[:-1] else None


if __name__ == "__main__":
    if "--person" in sys.argv:
        if not arg("--person"):
            sys.exit("usage: generate_ha_package.py --person <id> [--name <Name>]")
        write_person(arg("--person"), arg("--name"))
        sys.exit()
    out = render()
    if "--check" in sys.argv:
        if PACKAGE.read_text(encoding="utf-8") != out:
            sys.exit(f"{PACKAGE.name} is out of date: run python3 tools/generate_ha_package.py and commit it")
        print(f"{PACKAGE.name} is up to date")
    else:
        PACKAGE.write_text(out, encoding="utf-8")
        print(f"{PACKAGE}: {len(METRICS)} metric sensors")
