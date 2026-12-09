<div align="center">

# 🤝 CoAttend

### *Co-Attention for AI Conferences — Find Who in Your Network Is Co-Attending NeurIPS*

[**English**](./README.md) · [**简体中文**](./README.zh-CN.md) · [**🌐 Interactive Homepage**](https://gouqi12138.github.io/CoAttend/)

[![CI](https://github.com/GouQi12138/CoAttend/actions/workflows/ci.yml/badge.svg)](https://github.com/GouQi12138/CoAttend/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-38bdf8.svg)](./LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-86efac.svg)](./pyproject.toml)
[![Privacy: 100% Local](https://img.shields.io/badge/Privacy-100%25%20Local-fde047.svg)](#privacy--responsible-use)
[![NeurIPS 2026 Ready](https://img.shields.io/badge/NeurIPS-2026%20Ready-a78bfa.svg)](#quick-start)

> *"See who from your LinkedIn is in town for NeurIPS (Sydney / Atlanta / Paris) right now — stop finding out your friends were there from their airport tweets."*

</div>

- 🎯 **Your Conference Serendipity Hack**: See who from your LinkedIn is in town for NeurIPS (**Sydney / Atlanta / Paris / Virtual**) right now — 20,000 attendees, 10 seconds to spot every connection in the venue and which poster they're standing at.
- ☕ **Don't Wait Until the Post-Conf Recap**: Generate your personal NeurIPS coffee & dinner hit-list from LinkedIn, Google Contacts, CSV, JSON, or TXT in one command.
- 🕵️ **Your Personal Radar for 20,000-Person AI Conferences — Zero Cloud Uploads, 100% Local**: Everything runs locally on your machine; your contacts and credentials are never uploaded to third-party servers.
- 🔍 **Dual-Source Coverage**:
  1. **NeurIPS Official App Attendee Directory (Algolia `attendees-prod`)** — registered attendees who opted in to visibility in the official NeurIPS mobile app (uses your own attendee sign-in token bundle).
  2. **NeurIPS Public Accepted Papers Dataset (`neurips-<year>-orals-posters.json`)** — works **out of the box with zero login**, covering all accepted paper authors with multi-site session labels and poster locations.

---

## Zero-Install Web App & Prebuilt Binaries

1. **🔖 Step 1 · 1-Click LinkedIn Browser Exporter (macOS / Windows / Linux)**: Works in **Safari, Chrome, Edge, Arc, Brave, and Firefox** — copy [`docs/linkedin-helper.js`](./docs/linkedin-helper.js) into DevTools Console (`⌘⌥J` on Mac Chrome/Edge/Arc, `⌘⌥C` on Mac Safari, `Ctrl+Shift+J` on Win/Linux) or drag the bookmarklet from the homepage to export `Connections.csv` (includes Safari-safe `⬇ Download CSV` and `📋 Copy CSV` buttons in the corner HUD).
2. **🌐 Step 2 · In-Browser Web Matcher (Zero Install, 100% Local)**: Open **[gouqi12138.github.io/CoAttend](https://gouqi12138.github.io/CoAttend/)**, drop your `Connections.csv` (or paste names), and intersect against the auto-refreshed **1.18 MB NeurIPS 2026 index** right inside your browser — zero uploads. Optionally drop `bundle.json` to query the ~19.7k visible NeurIPS App attendees directly via Algolia CORS.
3. **⬇ Optional · Standalone Desktop Executables**: Download prebuilt single-file binaries for **Windows (`.exe`), macOS (`arm64`), and Linux (`x64`)** from **[GitHub Releases](https://github.com/GouQi12138/CoAttend/releases/latest)** *(on macOS, run `chmod +x coattend-macos-arm64 && xattr -d com.apple.quarantine coattend-macos-arm64` once before first run)*.

---

## Quick Start

```bash
git clone https://github.com/GouQi12138/CoAttend.git
cd CoAttend

python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -e ".[dev]"
```

### 1. Get your contacts (`Connections.csv`)

Choose whichever works best for you:

- **Option A — Instant local browser export (no waiting)**:
  ```bash
  coattend fetch-linkedin --out Connections.csv
  ```
  Opens your locally installed Edge/Chrome with a dedicated persistent profile (`.cache/linkedin-browser-profile`, gitignored), waits for you to sign in if needed, scrolls your own Connections page at human pace, passively captures the page's loaded connections, extracts company names from headlines, and saves `Connections.csv`.
- **Option B — Official LinkedIn Data Archive (zero automation risk)**:
  Go to [LinkedIn Download your data](https://www.linkedin.com/mypreferences/d/download-my-data), select **Download larger data archive** (first radio option — LinkedIn moved `Connections` out of the individual checkboxes; archive typically arrives via email within 24–48 hours), and extract `Connections.csv`.
- **Option C — Any contact list**: Google Contacts CSV, generic CSV (`Name, Company`), JSON, or plain TXT (`Name, Company` per line).

### 2. Run immediately (zero NeurIPS login needed — Paper Authors mode)

```bash
coattend match \
  --contacts Connections.csv \
  --location sydney \
  --out output/matches.csv \
  --html output/report.html
```

- Automatically downloads & caches `neurips-2026-orals-posters.json` in `.cache/` (re-runs take <1s).
- Generates a self-contained **bilingual (`EN / 中文`) interactive HTML report** (`output/report.html`) with live search and site/confidence filters.
- Handles LinkedIn's `Notes:` preamble, UTF-8 BOM, Google Contacts CSV, generic CSV (`Name, Company`), JSON, and TXT (`Name, Company` per line).

### 3. Enable NeurIPS Official App Attendee Directory (non-author attendees too)

The NeurIPS mobile app queries Algolia's `attendees-prod` index with a read-only search key scoped server-side to `visible:true`, returned by `POST https://neurips.cc/api/mobile/request-tokens/` at sign-in.

**Option A — One-command sign-in (recommended, verified live on NeurIPS 2026):**
```bash
coattend login-web --out bundle.json
```
*(Passwordless / email-link accounts can instead pass a browser `sessionid` cookie via `--sessionid`.)*

**Option B — Manual fallback (capture from your own NeurIPS App sign-in)** (same bundle format as [`toorcn/neurips-mcp`](https://github.com/toorcn/neurips-mcp)):
1. Route your phone (or iPad app on macOS) through an HTTPS proxy you control (e.g. `mitmproxy` / Proxyman).
2. Sign out and back in to the official NeurIPS app.
3. Save the JSON response body of `POST https://neurips.cc/api/mobile/request-tokens/` as `bundle.json` (gitignored).

Verify your credentials:
```bash
coattend check-auth --bundle bundle.json
```

Run dual-source matching (Official App Directory + Paper Authors):
```bash
coattend match \
  --contacts Connections.csv \
  --bundle bundle.json \
  --out output/matches.csv \
  --html output/report.html \
  --json output/matches.json
```

---

## How Matching & Disambiguation Work

Academic conferences have heavy name collisions (in NeurIPS 2026 alone, 1,721 distinct author names map to multiple `author_id`s — up to 22 distinct authors sharing one name). To avoid noisy false positives:

- **Distinct identity indexing**: Paper authors are keyed by NeurIPS `author_id` rather than merged by name string.
- **Name normalization**: Strips diacritics (`Félix` → `Felix`, `Müller` → `Muller`), LinkedIn credentials (`PhD`, `Dr.`, `MBA`), emojis, and parenthetical pronouns; handles reversed East Asian name order (`Zhang Wei` ↔ `Wei Zhang`), space-split Romanized names (`Weijia Chen` ↔ `Wei Jia Chen`), and middle names/initials (`John M. Doe` ↔ `John Doe`).
- **Affiliation normalization & headline extraction**: Recognizes common lab/university aliases (`MIT`, `CMU`, `UC Berkeley`, `MSR` ↔ `Microsoft Research`, `FAIR` ↔ `Meta`, `Google DeepMind` ↔ `Google`, etc.) while ignoring generic words (`University`, `Research`, `Labs`, `AI`) so `"Stanford University"` never falsely matches `"Harvard University"`. Also extracts current company/institution from LinkedIn headlines (`"Research Scientist @ Stanford (ex-Google)"` → `"Stanford"`).
- **Multi-site filtering (`--location`)**: Filters both App Directory attendees (`location_id`) and Paper Authors (`session`) by conference site (`sydney`, `atlanta`, `paris`, `virtual`).
- **Fast, resilient Algolia lookups**: Uses Algolia's multi-query batch endpoint (`/1/indexes/*/queries`, 30 contacts per request) with automatic failover across Algolia's 4 official hosts and per-batch local caching (`.cache/algolia-attendees-<year>.json`).
- **Confidence tiers**:
  - `HIGH`: Strong name match **and** confirmed affiliation (or unique exact match across both App Directory & Paper Authors).
  - `MEDIUM`: Unique strong name match where affiliation differs or is missing (catches job changers and recent graduates).
  - `LOW`: Multiple NeurIPS profiles share the name without affiliation confirmation, or fuzzy-only name match.
- **Cross-source homonym guard**: Links App Directory `authorships` paper IDs and affiliations across sources; if one source confirms the person's affiliation and the other source only has an ambiguous homonym at an unrelated institution, the unrelated homonym is dropped rather than merged.

---

## CLI Reference

*(Both `coattend` and the legacy alias `neurips-match` are installed automatically.)*

| Command | Purpose |
|---|---|
| `coattend fetch-linkedin` | Open local Edge/Chrome to export your own LinkedIn Connections page to `Connections.csv` |
| `coattend match -c <file>` | Match contacts against NeurIPS sources (`--source auto\|both\|directory\|papers`, `--location sydney\|atlanta\|paris`, `--min-confidence high\|medium\|low`, `--company-filter`, `--out`, `--json`, `--html`) |
| `coattend login-web` | Sign in with your `neurips.cc` account to save `bundle.json` |
| `coattend check-auth` | Verify `bundle.json` / env vars against Algolia `attendees-prod` |
| `coattend sync-papers` | Pre-download / refresh `neurips-<year>-orals-posters.json` |

---

## Privacy & Responsible Use

- **Your own account & contacts only**: Use only your own NeurIPS token bundle and contact exports.
- **Visible attendees only**: The Algolia search key is restricted server-side to `visible:true`; opted-out attendees are never accessible.
- **No bulk scraping**: The tool queries Algolia strictly per contact in your list with rate limiting (`--min-interval`, default `0.2s`) and local query caching (`.cache/algolia-attendees-<year>.json`).
- **Keep secrets out of Git**: `.env`, `bundle.json`, `Connections*.csv`, `.cache/`, and output reports are all in `.gitignore`. Delete cached attendee data after the conference.

## License

MIT
