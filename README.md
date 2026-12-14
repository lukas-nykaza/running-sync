# Running Sync

A private running dashboard that runs on your own Mac. It keeps a copy of every run as the
original `.fit` file and turns them into:

- **Weekly, monthly and yearly mileage** charts with summary tiles
- **Every run on a map**: splits in miles or km, pace / heart rate / elevation charts, route
  colored by pace or heart rate, steps and temperature
- **Explorer tiles**: every map tile you've run through, your biggest fully-visited square,
  and the new tiles each run discovered
- **A heatmap** of every route you've run
- **Shoe tracking**: assign a shoe to each run and watch its mileage add up, with a retire target
  for each shoe (500 miles unless you change it)
- **Log a run by hand** (distance and time) when you didn't record it; it counts toward every total
- **Log cross training** (just the time): it counts as running miles, the time less 10 minutes at 7:30 a mile, stacked in its own colour on the charts and counted in every total (but not toward shoes)
- **Wellness**: sleep, resting heart rate, HRV and sleeping heart rate each night, with HRV and
  resting heart rate shown against your own normal range (needs your watch to share wellness data
  with Intervals.icu)

Your data never leaves your computer: no accounts on this project, no cloud. You can also open
the dashboard on your phone (see [On your phone](#on-your-phone)), or, if you choose to, host it
privately on Google Cloud to open it anywhere (see [In the cloud](#in-the-cloud-optional)).

New runs arrive on their own: watch → your watch's app → [Intervals.icu](https://intervals.icu)
(free) → this project, every hour.

## What you need

- A Mac (the background jobs use macOS's `launchd`)
- Python 3.9 or newer. macOS includes it: run `python3 --version` in Terminal to check. There's
  nothing else to install.
- A free [Intervals.icu](https://intervals.icu) account connected to your watch. Built and
  tested with COROS; Intervals.icu also connects to Garmin, Polar, Suunto and Wahoo, which
  should work the same way.

## Setup

1. **Get the code.** In Terminal:
   ```
   git clone https://github.com/lukas-nykaza/running-sync.git
   cd running-sync
   ```
2. **Connect your watch to Intervals.icu.** Sign up at https://intervals.icu, then in
   Settings connect your watch (e.g. COROS). Intervals.icu imports your recent history.
3. **Add your API key.** In Intervals.icu Settings → **Developer Settings**, generate an API
   key. Then:
   ```
   cp .env.example .env
   open -e .env
   ```
   Replace `your_key_here` with the key and save. (`.env` is never uploaded anywhere.)
4. **Download your runs.** Pick how far back to go:
   ```
   python3 sync_fit.py --since 2024-01-01
   ```
   Runs are saved as `.fit` files in `COROS/`. Walks, rides and other activities are skipped.
5. **Keep them coming every hour**, in the background:
   ```
   bash install_schedule.sh
   ```
6. **Start the dashboard** (it runs in the background and starts when you log in):
   ```
   bash install_dashboard.sh
   ```
   Then open **http://127.0.0.1:8765** in your browser. The first start reads every file,
   which takes about 30 seconds for a few thousand runs; after that it's instant.

Tip: in Safari, **File → Add to Dock** makes the dashboard its own app on your Mac.

### Already have `.fit` files?

Drop them into `COROS/`, `HealthFit/` or `garmin/` (create the folder if needed) and reload
the dashboard. Any file name works, e.g. Garmin's `12345678_ACTIVITY.fit` or HealthFit exports;
files that aren't runs are skipped. If the same run is in two folders with the same start time,
it's counted once.

## On your phone

The dashboard works on a phone too, and you can add it to your Home Screen like an app. The
safe way to reach your Mac from your phone is [Tailscale](https://tailscale.com) (free), which
links your own devices privately:

1. Install Tailscale on the Mac and the phone, and log in to the same account on both.
2. Run `bash install_dashboard.sh` again; it prints your phone address, something like
   `http://your-mac.tailXXXX.ts.net:8765`. The dashboard's footer on the Mac shows it too.
3. On the phone, with Tailscale on, open that address in Safari, then
   Share → **Add to Home Screen**.

Only your Mac and devices signed in to your Tailscale account can open the dashboard; anyone
else on the same Wi-Fi is refused. Your Mac needs to be awake.

To use your own Home Screen icon, save a square image as `icon.png` in this folder, then remove
the Home Screen icon and add it again (iOS only reads the icon when it's added).

## In the cloud (optional)

To open the dashboard anywhere, even with your Mac asleep or off, you can host it on Google
Cloud instead. It stays private: Google sign-in lets in only your Google account. One person's
use fits within Google Cloud's free tiers or costs pennies a month, but you need a Google Cloud
project with billing turned on. Your runs and settings are stored in a private Cloud Storage
bucket in that project, so with this option your data does leave your computer.

1. Install the [gcloud CLI](https://cloud.google.com/sdk/docs/install), then sign in and pick
   your project:
   ```
   gcloud auth login
   gcloud config set project YOUR_PROJECT_ID
   ```
2. Set it up: `bash deploy_gcp.sh`. With a personal Google account, sign-in (Identity-Aware
   Proxy) also needs an OAuth client that only the Cloud Console can make: the script prints the
   steps, ending with `bash deploy_gcp.sh --sign-in`. Until then the dashboard refuses everyone.
3. Copy your runs, shoes and settings up once: `bash deploy_gcp.sh --copy-data`.
4. Open the address it printed on your phone, sign in, then Share → **Add to Home Screen**.

From then on the cloud copy is the one that changes: new runs arrive there every hour, and the
shoes and runs you log on the phone are saved there. Turn off the Mac's copies with
`bash install_schedule.sh --remove` and `bash install_dashboard.sh --remove`, so you don't end
up with two versions that drift apart. After you change the code, run `bash deploy_gcp.sh`
again to update the cloud copy.

## Everyday use

| | |
|---|---|
| Open the dashboard | http://127.0.0.1:8765 (or `python3 dashboard.py`) |
| Download older runs | `python3 sync_fit.py --since 2023-01-01` |
| Check the hourly sync | `sync.log` gets a line every hour |
| Map one run on its own | `python3 fit_map.py 2026-10-18` (any words from the file name) |
| Stop the hourly sync | `bash install_schedule.sh --remove` |
| Stop the dashboard | `bash install_dashboard.sh --remove` |

After changing any `.py` file, restart the dashboard with `bash install_dashboard.sh`. Changes to
the `*_template.html` pages show up on the next reload.

If you move this folder, run both install scripts again so the background jobs point to the new
place.

## Your data

Everything stays in this folder and is listed in `.gitignore`, so it's never committed:

| File / folder | What it is |
|---|---|
| `COROS/`, `HealthFit/`, `garmin/` | Your runs (`.fit` files). Back these up. |
| `shoes.json` | Your shoes and which run used which. Back this up too. |
| `.env` | Your Intervals.icu API key |
| `state.json` | Which runs the sync already downloaded, so nothing downloads twice |
| `*_cache.json` | Distances, tiles and simplified routes; rebuilt automatically if deleted |
| `sync.log`, `*.out`, `*.err` | Logs |

## How it's built

Standard-library Python only, no packages to install. The pages are plain HTML and JavaScript,
with maps from [Leaflet](https://leafletjs.com) and map images from OpenStreetMap and Esri
(loaded from the internet when you view a map).

| File | What it does |
|---|---|
| `sync_fit.py` | Downloads new runs from Intervals.icu |
| `dashboard.py` | The local web server and the dashboard pages |
| `fit_map.py` | Reads `.fit` files; the single-run map page (also works on its own) |
| `explorer.py` | Explorer tiles, the biggest square and new tiles per run |
| `heatmap.py` | Simplified routes for the heatmap |
| `shoes.py` | Shoe mileage |
| `*_template.html` | The page layouts |
| `install_schedule.sh`, `install_dashboard.sh` | Set up the background jobs |

## Troubleshooting

- **"No runs yet"**: check `.env` has your key, then run `python3 sync_fit.py --dry-run`.
- **SSL certificate error** with Python from python.org: run "Install Certificates.command" from
  the Python folder in Applications.
- **HTTP 401/403 from Intervals.icu**: the key in `.env` is wrong; use the API key from
  Developer Settings, not your athlete ID.
- **Dashboard won't load**: run `bash install_dashboard.sh` again and check `dashboard.err`.

## License

MIT; see [LICENSE](LICENSE).
