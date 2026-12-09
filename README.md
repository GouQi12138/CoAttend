# neurips-network-matcher

Find who in your contact network (LinkedIn, Google Contacts, CSV, JSON, or plain list) is attending **NeurIPS** — by intersecting your local contacts against:

1. **NeurIPS Official App Attendee Directory (Algolia `attendees-prod`)** — covers registered attendees who opted in to visibility in the official NeurIPS mobile app (requires your own attendee sign-in token bundle).
2. **NeurIPS Public Accepted Papers Dataset (`neurips-<year>-orals-posters.json`)** — works **out of the box with zero login**, covering all accepted paper authors with multi-site session labels (**Sydney**, **Atlanta**, **Paris**, **Virtual**) and poster locations.

Everything runs **locally**; your contacts and credentials are never uploaded to third-party services.

---

## Quick Start

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -e ".[dev]"
```

### 1. Get your contacts (`Connections.csv`)

Choose whichever works best for you:

- **Option A — Official LinkedIn Data Archive (zero automation risk)**:
  Go to [LinkedIn Download your data](https://www.linkedin.com/mypreferences/d/download-my-data), select **Download larger data archive** (first radio option — LinkedIn moved `Connections` out of the individual checkboxes; archive typically arrives via email within 24–48 hours), and extract `Connections.csv`.
- **Option B — Instant local browser export (no waiting)**:
  ```bash
  neurips-match fetch-linkedin --out Connections.csv
  ```
  Opens your locally installed Edge/Chrome with a dedicated persistent profile (`.cache/linkedin-browser-profile`, gitignored, `navigator.webdriver = false`), waits for you to sign in if needed, scrolls your own Connections page at human pace, passively captures the page's loaded connections, extracts company names from headlines, and saves `Connections.csv`.
- **Option C — Any contact list**: Google Contacts CSV, generic CSV (`Name, Company`), JSON, or plain TXT (`Name, Company` per line).

### 2. Run immediately (no NeurIPS login needed — Paper Authors mode)

```bash
neurips-match match \
  --contacts Connections.csv \
  --location sydney \
  --out matches.csv \
  --html report.html
```

- Automatically downloads & caches `neurips-2026-orals-posters.json` in `.cache/` (re-runs take <1s).
- Handles LinkedIn's `Notes:` preamble, UTF-8 BOM, Google Contacts CSV, generic CSV (`Name, Company`), JSON, and TXT (`Name, Company` per line).

### 3. Enable NeurIPS Official App Attendee Directory (non-author attendees too)

The NeurIPS mobile app queries Algolia's `attendees-prod` index with a read-only search key scoped server-side to `visible:true`, returned by `POST https://neurips.cc/api/mobile/request-tokens/` at sign-in.

**Option A — One-command sign-in (recommended, verified live on NeurIPS 2026):**
```bash
neurips-match login-web --out bundle.json
```
*(Passwordless / email-link accounts can instead pass a browser `sessionid` cookie via `--sessionid`.)*

**Option B — Manual fallback (capture from your own NeurIPS App sign-in)** (same bundle format as [`toorcn/neurips-mcp`](https://github.com/toorcn/neurips-mcp)):
1. Route your phone (or iPad app on macOS) through an HTTPS proxy you control (e.g. `mitmproxy` / Proxyman).
2. Sign out and back in to the official NeurIPS app.
3. Save the JSON response body of `POST https://neurips.cc/api/mobile/request-tokens/` as `bundle.json` (gitignored).

Verify your credentials:
```bash
neurips-match check-auth --bundle bundle.json
```

Run dual-source matching (Official App Directory + Paper Authors):
```bash
neurips-match match \
  --contacts Connections.csv \
  --bundle bundle.json \
  --out matches.csv \
  --html report.html \
  --json matches.json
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

| Command | Purpose |
|---|---|
| `neurips-match fetch-linkedin` | Open local Edge/Chrome to export your own LinkedIn Connections page to `Connections.csv` |
| `neurips-match match -c <file>` | Match contacts against NeurIPS sources (`--source auto\|both\|directory\|papers`, `--location sydney\|atlanta\|paris`, `--min-confidence high\|medium\|low`, `--company-filter`, `--out`, `--json`, `--html`) |
| `neurips-match sync-papers` | Pre-download / refresh `neurips-<year>-orals-posters.json` |
| `neurips-match check-auth` | Verify `bundle.json` / env vars against Algolia `attendees-prod` |
| `neurips-match login-web` | Attempt to obtain `bundle.json` using your `neurips.cc` web account |

---

## Privacy & Responsible Use

- **Your own account & contacts only**: Use only your own NeurIPS token bundle and contact exports.
- **Visible attendees only**: The Algolia search key is restricted server-side to `visible:true`; opted-out attendees are never accessible.
- **No bulk scraping**: The tool queries Algolia strictly per contact in your list with rate limiting (`--min-interval`, default `0.2s`) and local query caching (`.cache/algolia-attendees-<year>.json`).
- **Keep secrets out of Git**: `.env`, `bundle.json`, `Connections.csv`, `.cache/`, and output reports are all in `.gitignore`. Delete cached attendee data after the conference.

## License

MIT
