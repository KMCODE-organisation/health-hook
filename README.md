<p align="center">
  <img src="HealthHook/Assets.xcassets/AppIcon.appiconset/AppIcon.png" width="128" alt="Health Hook icon">
</p>

<h1 align="center">Health Hook</h1>

<p align="center">
  Send your Apple Health data to <b>your own Home Assistant</b>: no cloud, no account, no subscription.<br>
  <a href="#français">Français plus bas</a>
</p>

---

Health Hook is a small iOS app (SwiftUI, no dependencies) that reads the Apple Health data you choose and posts it
as JSON to a [Home Assistant](https://www.home-assistant.io) webhook. A ready-made Home Assistant package turns it into
sensors, keeps a daily journal and can optionally write a short AI summary of your health trends.

The Home Assistant companion app does not expose HealthKit data; Health Hook fills that gap. Anything that writes to
Apple Health works as a source: iPhone, Apple Watch, smart rings, scales, blood pressure monitors…

## Features

- **~50 metrics**, selectable in the app: activity (steps, distances, energy, exercise…), heart (heart rate with daily
  min / avg / max, resting HR, HRV, blood oxygen, VO2 max, blood pressure…), sleep, body (weight, body fat…),
  mobility, sound exposure, nutrition.
- **Sends when Apple Health gets new data**, even when the app is closed (HealthKit background delivery: iOS wakes
  the app at most once an hour per data type), when you pull to refresh, and from a `healthhook://send` link (e.g. in
  a Home Assistant notification).
- **Last 7 days** in every payload, so Home Assistant catches up on missed syncs.
  **One-tap import of a full year** of history.
- **Home Assistant package**: one sensor per metric (long-term statistics included), a daily **journal**
  (`journal.jsonl`, one line per day, kept forever, ~1 KB/day), an **app expiration** sensor and reminder.
- **Optional AI summary** with any Home Assistant AI Task provider (OpenAI, Anthropic, Google, Ollama…): a short,
  balanced reading of your days, in the morning and the evening at the times set in the app (**Goals and summary**,
  with your step, exercise and sleep goals), and after a pull to refresh. The journal script prepares the figures
  (the last 14 days, your usual range for each metric over 90 days, recent measurements, what stands out, goals) so
  the model interprets instead of calculating; it first writes an analysis that checks each point against the
  figures (kept in the `analysis` attribute), then the summary. A single unusual reading or a calm day does not
  read as a worrying trend. The input has a fixed size, whatever the length of your history.
- The webhook URL is stored in the iOS Keychain. Health data only goes to your Home Assistant.

## How it works

```
Apple Health ──(HealthKit, on the iPhone)──▶ Health Hook ──HTTPS POST──▶ Home Assistant webhook
                                                                          ├─ sensors  sensor.health_hook_*
                                                                          ├─ journal  /config/health_hook/journal.jsonl
                                                                          └─ (optional) AI summary + notification
```

## Requirements

- A **Mac** with **Xcode 15+** and [XcodeGen](https://github.com/yonaskolb/XcodeGen) (`brew install xcodegen`).
- An **iPhone** with **iOS 17+**.
- An **Apple ID**. A free account works (the app must then be reinstalled every 7 days, see below).
- **Home Assistant 2024.10+** reachable from the iPhone over HTTPS (Home Assistant Cloud, reverse proxy, VPN…);
  **2025.8+** for the optional AI summary (AI Task).

The app is not on the App Store: you build it yourself with Xcode. That is what keeps it free and private.

## Setup

### 1. Home Assistant

1. Enable packages in `configuration.yaml`, if not done yet:
   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```
2. Add a random webhook id to `secrets.yaml` (`openssl rand -hex 24` gives one):
   ```yaml
   health_hook_webhook_id: 3f9c…
   ```
3. Copy [`homeassistant/packages/health_hook.yaml`](homeassistant/packages/health_hook.yaml) to `/config/packages/`
   and [`homeassistant/health_hook/journal.py`](homeassistant/health_hook/journal.py) to `/config/health_hook/`.
   Optional: [`health_hook_summary.yaml`](homeassistant/packages/health_hook_summary.yaml) for the AI summary.
4. In `health_hook.yaml` (and `health_hook_summary.yaml`), replace `notify.notify` with your phone's notify action
   (e.g. `notify.mobile_app_my_iphone`).
5. Check the configuration and restart Home Assistant.

Your webhook URL is `https://<your Home Assistant URL>/api/webhook/<the id>`. Treat it like a password: anyone who has
it can write to these sensors.

### 2. The app

```bash
git clone https://github.com/KMCODE-organisation/health-hook.git
cd health-hook
```

Create your personal settings file (ignored by git, so `git pull` never conflicts with it):

```bash
cp Local.xcconfig.example Local.xcconfig
```

and fill it in:

- `BUNDLE_ID_PREFIX`: something unique to you (e.g. `com.yourname`); the app id becomes `<prefix>.healthhook`.
- `DEVELOPMENT_TEAM`: your Team ID. If you don't know it, leave it empty, open the project, pick your team in
  *Signing & Capabilities*, then run `grep -m1 DEVELOPMENT_TEAM HealthHook.xcodeproj/project.pbxproj`.

```bash
xcodegen
open HealthHook.xcodeproj
```

On the iPhone, enable **Developer Mode** (Settings → Privacy & Security), plug it in, and press ▶︎ in Xcode.
The first time, trust your certificate in Settings → General → VPN & Device Management.

### 3. First launch

1. Give the app its webhook URL, one of three ways (the app always asks you to confirm the address):
   - **Setup link**: in Home Assistant, run the script **Health Hook — send the setup link** (Settings → Automations
     & scenes → Scripts) with the address the iPhone uses to reach Home Assistant, then tap the notification.
   - **QR code**: on your Mac, `brew install qrencode`, then `./tools/setup-qr.sh` (asks for the URL) and scan the
     code with the iPhone's Camera app. Made locally: the URL is not sent anywhere.
   - **By hand**: paste it in the app and tap **Save**.
2. Allow access to the Health data (iOS asks once per data type).
3. Choose the data to send in **Data to send**.
4. Optional: tap **Send 1 year of history** to fill the journal.

### Several people (one iPhone each)

The packages above are for one person. For another iPhone on the same Home Assistant, generate a separate set:

```sh
python3 tools/generate_ha_package.py --person alex --name Alex
```

This writes `build/alex/health_hook_alex.yaml` and `build/alex/health_hook_alex_summary.yaml` (optional AI summary):
the same packages with their own webhook secret (`health_hook_alex_webhook_id`), sensors
(`sensor.health_hook_alex_steps`…), events, scripts and journal (`/config/health_hook/journal_alex.jsonl`; the
same `journal.py` serves everyone). Copy them to `/config/packages/`, add the secret, set Alex's notify action and
restart. Install the app on Alex's iPhone the same way and give it Alex's webhook URL (`Health Hook Alex — send the
setup link`). The first person's packages stay unchanged.

## Free Apple account: the 7-day limit

With a free account, the signing profile expires 7 days after install and the app stops opening. Two helpers:

- **Reminder**: the app sends its expiration date; Home Assistant notifies you the day before
  (`sensor.health_hook_app_expiration`).
- **Automatic reinstall** from your Mac: [`tools/reinstall.sh`](tools/reinstall.sh), installed as a launchd agent by
  `./tools/install-auto-reinstall.sh`. Every hour, when the app expires in less than 2 days and the iPhone is on the
  same Wi-Fi as the Mac (tick *Connect via network* once in Xcode → Devices and Simulators) or plugged in, it pulls,
  rebuilds, renews the profile and reinstalls. Log: `~/Library/Application Support/HealthHook/reinstall.log`.

With a paid Apple Developer account, profiles last one year.

## Payload

```json
{
  "steps": 8342,
  "sleep": 7.2,
  "heart_rate": 64, "heart_rate_min": 52, "heart_rate_avg": 71, "heart_rate_max": 148,
  "hrv": null,
  "dates": { "heart_rate": "2026-11-23T21:58:00Z" },
  "days": [ { "date": "2026-11-17", "steps": 10275, "sleep": 6.9, "heart_rate_avg": 70 }, "…7 days" ],
  "source": "health",
  "sent_at": "2026-11-23T22:12:42Z",
  "expires_at": "2026-11-30T16:42:11Z",
  "wakes": [ { "at": "2026-11-23T21:05:10Z", "source": "health", "result": "locked", "background": true, "count": 1 } ],
  "settings": { "goals": { "steps": 8000, "exercise_time": 30, "sleep": 7.5 },
                "summary": { "morning": "08:30", "evening": "21:00" } }
}
```

- One top-level key per **selected** metric. `null` = selected but no data: daily totals become `0` in Home Assistant,
  other sensors become *unknown*. Unselected metric = key absent: the sensor keeps its value.
- Daily totals (steps, energy, nutrition…) are **today's** totals; other metrics are the **latest sample** (its date in
  `dates`). Sleep is the night that ended today.
- `days`: daily totals / averages for the last 7 days (30-day batches for a history import).
- `source`: `health` (new Health data), `manual` (pull to refresh, triggers the AI summary), `link`, `background`,
  `settings`, `history`. Once the journal is updated, Home Assistant fires `health_hook_synced` (with `source`, not
  for `history`) and, for `manual`, `health_hook_manual_sync`.
- `wakes`: the last 10 automatic syncs, newest first, and their `result`: `sent`, `locked` (iPhone locked, Health
  unreadable), `throttled` (less than 5 minutes after the previous sync), `failed`. `background`: false when the app
  was open. Shows whether and when iOS wakes the app (also listed in the app, under *Automatic syncs*). Kept in the
  `payload` attribute of `sensor.health_hook_last_sync`.
- `settings`: goals and AI summary times set in the app (a goal or time that is off is absent). In
  `sensor.health_hook_settings` (attributes `goals`, `summary`) and in the journal folder (`settings.json`).

Keys and units: [`HealthHook/Catalog.swift`](HealthHook/Catalog.swift). The Home Assistant package is generated from
[`tools/generate_ha_package.py`](tools/generate_ha_package.py): add a metric in both places (`tools/check.py`, run
by CI, fails if they differ).

## Privacy

Health Hook has no server and no analytics. Data is read on the iPhone and sent only to the webhook URL you enter.
The optional AI summary sends aggregated figures to the AI provider you configured in Home Assistant; use a local
model (e.g. Ollama) to keep everything at home.

## Limitations

- iOS keeps Health data encrypted while the iPhone is locked: syncs only work when it is unlocked (a wake-up while it
  is locked is skipped and the app asks iOS for a background refresh about 15 minutes later to catch up; iOS decides
  when it actually runs). Automatic syncs are at least 5 minutes apart.
- iOS decides when to wake the app and may delay it (Low Power Mode, app rarely used). Pull to refresh always sends.
- Each user builds the app with their own Apple ID (no App Store or TestFlight distribution).

## Contributing

Issues and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md) (adding a Health metric is a
three-file change). Please never post your webhook URL or real health data.

## License

[MIT](LICENSE). Not affiliated with Apple or the Open Home Foundation. Health Hook is not a medical device and its
summaries are not medical advice.

---

## Français

**Health Hook** envoie les données d'Apple Santé que tu choisis vers **ton propre Home Assistant**, sans cloud ni
abonnement. L'app iOS (SwiftUI, sans dépendance) envoie un JSON à un webhook ; le package Home Assistant fourni crée un
capteur par donnée, tient un **journal quotidien** et peut rédiger un **bilan court par IA** (facultatif).

**Ce qu'il faut** : un Mac avec Xcode 15+ et XcodeGen, un iPhone en iOS 17+, un Apple ID (un compte gratuit suffit :
l'app doit alors être réinstallée tous les 7 jours), un Home Assistant joignable en HTTPS depuis l'iPhone.

**Installation**
1. Home Assistant : active les packages, ajoute `health_hook_webhook_id` dans `secrets.yaml`, copie
   `homeassistant/packages/health_hook.yaml` dans `/config/packages/` et `homeassistant/health_hook/journal.py` dans
   `/config/health_hook/` (et `health_hook_summary.yaml` pour le bilan IA), remplace `notify.notify` par la
   notification de ton téléphone, redémarre.
2. L'app : `cp Local.xcconfig.example Local.xcconfig`, renseigne `BUNDLE_ID_PREFIX` et `DEVELOPMENT_TEAM` dans
   `Local.xcconfig` (ignoré par git), puis `xcodegen`,
   `open HealthHook.xcodeproj`, Mode développeur sur l'iPhone, ▶︎.
3. Premier lancement : donne l'URL `https://<ton Home Assistant>/api/webhook/<id>` à l'app, au choix avec le script
   HA « Health Hook — send the setup link » (notification à toucher), avec un QR code fait sur le Mac
   (`./tools/setup-qr.sh`, avec `qrencode`) scanné par l'appareil photo, ou en la collant ; l'app demande toujours
   confirmation. Autorise Santé, choisis les données, puis « Envoyer 1 an d'historique » si tu veux remplir le journal.

**Envois** : dès qu'Apple Santé reçoit de nouvelles données, même app fermée (iOS réveille l'app au plus une fois par
heure et par type de donnée ; envois espacés d'au moins 5 minutes ; pas quand l'iPhone est verrouillé : l'app redemande alors un envoi à iOS un peu plus tard ; la liste « Envois
automatiques » de l'app et la clé `wakes` du JSON montrent ce qui s'est passé), en tirant vers
le bas (déclenche aussi un bilan IA) et via le lien `healthhook://send`. Chaque envoi contient aussi les 7 derniers jours.

**Bilan IA** (facultatif, `health_hook_summary.yaml`) : le matin et le soir aux heures réglées dans l'app
(**Objectifs et bilan**, avec tes objectifs de pas, d'exercice et de sommeil) et quand tu tires vers le bas. Le
script du journal prépare les chiffres (les 14 derniers jours, ta plage habituelle sur 90 jours pour chaque donnée,
les mesures récentes, ce qui sort de l'ordinaire, les objectifs) ; le modèle écrit d'abord une analyse qui vérifie
chaque point contre les chiffres (attribut `analysis`), puis le bilan. Une journée calme ou une mesure isolée ne
passe pas pour une tendance inquiétante. Un modèle qui raisonne (par ex. Claude Sonnet, réflexion adaptative) lit
mieux les données qu'un petit modèle.

**Plusieurs personnes** : `python3 tools/generate_ha_package.py --person alex --name Alex` crée dans `build/alex/`
les mêmes packages avec leur propre secret (`health_hook_alex_webhook_id`), leurs capteurs
(`sensor.health_hook_alex_…`), leur journal (`journal_alex.jsonl`) et leur bilan. On installe l'app sur l'iPhone
d'Alex et on lui donne l'URL de son webhook. Les packages de la première personne ne changent pas.

**Compte gratuit (7 jours)** : Home Assistant prévient la veille de l'expiration, et `tools/install-auto-reinstall.sh`
installe sur le Mac une tâche qui réinstalle l'app toute seule quand il reste moins de 2 jours (iPhone sur le même Wi-Fi
que le Mac, ou branché).

**Confidentialité** : aucun serveur, aucune statistique d'usage ; les données ne vont qu'à ton Home Assistant (et, si tu
actives le bilan, au fournisseur d'IA que tu as configuré : préfère un modèle local pour tout garder chez toi).
L'interface de l'app est en anglais et en français.

**Contribuer** : issues et pull requests bienvenues (en anglais de préférence), voir [CONTRIBUTING.md](CONTRIBUTING.md).
