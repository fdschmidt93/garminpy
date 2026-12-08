# garminpy

A local-first command-line tool and offline multi-sport dashboard for fetching, storing, and analysing your own Garmin Connect data. Everything stays on your machine as plain JSON — no cloud server, no database, and no network access inside the generated HTML dashboard.

> [!WARNING]
> **This repository is largely AI-generated.** It has an automated test suite and has been used on real Garmin data, but you should review the code before relying on it and expect occasional rough edges.

## Disclaimer

- `garminpy` is an independent project and is **not affiliated with or endorsed by Garmin**.
- It uses the unofficial [`garminconnect`](https://github.com/cyberjunky/python-garminconnect) library, which may break without notice and may conflict with Garmin's Terms of Service. Use it at your own risk.
- Use it with **your own account only**, and keep download rates moderate.
- **Not medical advice.** Fitness estimates, load ratios, benchmarks, coaching reports, and training plans are educational heuristics — consult a qualified healthcare or sports-medicine professional for injuries or health concerns.

## Installation

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

**Install as a CLI tool:**

```bash
uv tool install git+https://github.com/floschne/garminpy
garminpy --help
```

**Run from a local clone:**

```bash
git clone https://github.com/floschne/garminpy.git
cd garminpy
uv sync
uv run garminpy --help
```

## Quick Start

### Guided setup (`garminpy init`)

The quickest way to log in, download your daily health metrics and activities across all sports, prepare coaching storage, and build your offline dashboard is:

```bash
garminpy init --open
```

By default, `garminpy init` asks you interactively for your date range, metrics, sports, and whether to overwrite existing files. Already-downloaded past days and activity files are skipped automatically unless you pass `--force`.

For scripted or non-interactive runs:

```bash
garminpy init --from 2025-06-01 --yes --open             # accept flags/defaults without prompting
garminpy init --from 2025-06-01 --yes --force --open     # also re-download cached data & overwrite dashboard
```

### Manual step-by-step setup

1. **Authenticate once** (saves OAuth tokens to `~/.garminconnect`; override with `--token-dir` or `GARMINPY_TOKEN_DIR`):

   ```bash
   garminpy auth login
   garminpy auth status
   ```

2. **Download activities and daily metrics** (parallel workers with jitter and automatic backoff retries; past cached days are skipped unless `--force`):

   ```bash
   garminpy activities --type all --from 2025-06-01
   garminpy fetch hrv -d "$(date +%F)" -n 90
   garminpy fetch sleep -d "$(date +%F)" -n 90
   ```

3. **Build and open the offline HTML dashboard:**

   ```bash
   garminpy ui build --from 2025-06-01 --open
   ```

   Existing dashboard files and coaching versions are never overwritten silently — you'll be prompted to confirm (or pass `--force`).

## Offline Multi-Sport Dashboard

`garminpy ui build` writes a single self-contained HTML file (`garminpy-dashboard.html`) with zero external requests:

- **Sport & Subtype Switcher:** Filter across all sports or focus on a specific discipline (`Running`, `Cycling` → `Gravel Cycling`, `Road Biking`, `Mountain Biking`, `Hiking`, `Skiing`, `Strength`, `Swimming`, etc.).
- **Overview:** 7-day and 28-day volume/load KPIs, overnight HRV & RHR, cycling power telemetry (`eFTP`, Normalized Power, Efficiency Factor `W/bpm`, Intensity Factor, Variability Index, Peak Power Curve `5s / 1m / 5m / 20m / 60m`, `Grit / Flow`), alpine/winter metrics (`VAM`, peak altitude, vertical descent), and stacked HR & Power intensity zone bars.
- **Activities & Drilldown:** Searchable, sortable log with per-session lap splits and telemetry charts.
- **Trends & Overnight Health:** 25+ longitudinal metrics with clickable hide/show legends, smooth day-by-day hover crosshairs, and optional Average (deg 0), Rolling Mean/Median, Linear (deg 1), and Quadratic (deg 2) trend fits.
- **Peer & Sportiness Benchmarks:** Compare your VO2max, Resting HR, HRV, weekly volume, sleep, running pace, and cycling power-to-weight (`W/kg`) against age-group norms — from **Average Adult** up through **Recreationally Active**, **Trained / Club**, **Well-Trained / Competitive**, and **Elite** — powered by an offline peer-reviewed reference dataset (FRIEND 2022, Quer 2020, McKay 2022, Coggan & Allen, WMA, Walsh 2021).
- **Coach Tab:** Human-readable coaching reviews with a **Beginner / Intermediate / Expert** detail switcher, **version history** across different AI models and generation dates, styled tooltips on UI controls, and highlighted sports-science keywords with level-adapted hover definitions.

## Everyday CLI Commands

| Command | What it does |
|---|---|
| `garminpy init` | Guided setup: auth check, fetch metrics & activities, prepare coach store, build dashboard |
| `garminpy fetch <metric>` | Fetch daily metrics (`stats`, `heart_rate`, `steps`, `floors`, `sleep`, `stress`, `body_battery`, `respiration`, `spo2`, `hrv`, `training_readiness`, `training_status`, `hydration`, `rhr`) |
| `garminpy activities --type all` | Download activity index, per-second time series, and lap splits across sports |
| `garminpy data metrics\|show\|dump` | Inspect locally stored health metrics and date ranges |
| `garminpy analyse list\|summary\|weekly\|zones` | Activity summaries, weekly volume, and HR zone breakdowns (`--type all` or any sport) |
| `garminpy analyse run [id\|latest]` | Single-run report: splits, stops, optical-HR artefact detection, steady metrics, decoupling |
| `garminpy analyse compare\|trend\|durability\|efficiency\|tendon\|load\|critical-speed\|recovery` | Longitudinal fitness, mechanical/cardiovascular load, durability, and recovery models |
| `garminpy health daily\|flags` | Overnight health table and multi-day anomaly flags |
| `garminpy coach list\|show\|save` | Manage versioned multi-level coaching reports stored locally per sport, date, and model |
| `garminpy ui build [--open] [--force]` | Build the offline single-file HTML dashboard |
| `garminpy plan generate -r YYYY-MM-DD -g H:MM` | Research-grounded marathon plan generator (`plan evidence` lists citations) |

Run `<command> --help` on any subcommand for full options.

## Data Layout & Privacy

All downloaded data lives outside the repository under `~/.local/share/garminpy` (override with `--data-dir` or `GARMINPY_DATA_DIR`):

```text
<data dir>/
  <metric>/<YYYY-MM-DD>.json                    daily health metrics
  activities/<type>/list.json                   activity index
  activities/<type>/<id>/{summary,details,splits}.json
  coach/<sport>/<YYYY-MM-DD_HHMMSS>_<model>.json   versioned coaching reports
```

Keep `<data dir>`, `~/.garminconnect`, and `garminpy-dashboard.html` out of git — they contain private health and GPS data.

## Using with Coding Agents

Every CLI command supports `--json` with a stable `{meta, data}` envelope, and the repository ships a reusable cross-harness `sports-coach` skill. For agent conventions, JSON contracts, and coaching-skill workflows, see [AGENTS.md](AGENTS.md) and [.agents/skills/sports-coach/SKILL.md](.agents/skills/sports-coach/SKILL.md).

## Development

```bash
uv sync
uv run pytest -q
```

See [docs/design/primitives.md](docs/design/primitives.md) for module contracts and design notes.

## License

MIT — see [LICENSE](LICENSE).

## Acknowledgements

- [python-garminconnect](https://github.com/cyberjunky/python-garminconnect) for the Garmin Connect API client.
- [garth](https://github.com/matin/garth) for Garmin SSO authentication and token handling.
