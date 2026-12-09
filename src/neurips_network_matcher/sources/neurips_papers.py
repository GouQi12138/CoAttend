from __future__ import annotations

import html
import json
import os
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

import httpx

from ..models import AuthorRecord, PaperAppearance
from ..normalize import compare_names, name_tokens, normalize_name
from .http import build_http_client, format_network_error

KNOWN_LOCATIONS = ("Sydney", "Atlanta", "Paris", "Virtual")


def papers_url_for_year(year: int) -> str:
    return f"https://neurips.cc/static/virtual/data/neurips-{year}-orals-posters.json"


def default_papers_cache_path(cache_dir: Path, year: int) -> Path:
    return cache_dir / f"neurips-{year}-orals-posters.json"


def detect_location(session: str, room_name: str, virtual_url: str) -> str:
    blob = f"{session} {room_name} {virtual_url}".lower()
    for loc in KNOWN_LOCATIONS:
        if loc.lower() in blob:
            return loc
    return "Unknown"


def sync_papers_dataset(
    year: int = 2026,
    cache_dir: str | Path = ".cache",
    *,
    force: bool = False,
    max_age_hours: float = 24.0,
    on_progress: Callable[[int, int | None], None] | None = None,
    timeout: float = 120.0,
    proxy: str | None = None,
    attempts: int = 3,
) -> Path:
    """Download and cache the public NeurIPS orals+posters JSON atomically."""
    cache_path = Path(cache_dir)
    cache_path.mkdir(parents=True, exist_ok=True)
    target = default_papers_cache_path(cache_path, year)

    if not force and target.exists() and target.stat().st_size > 1000:
        age_hours = (time.time() - target.stat().st_mtime) / 3600.0
        if age_hours < max_age_hours:
            return target

    url = papers_url_for_year(year)
    tmp_path = target.with_suffix(".json.part")
    req_timeout = httpx.Timeout(connect=30.0, read=timeout, write=30.0, pool=30.0)
    last_exc: Exception | None = None

    for attempt in range(1, max(1, attempts) + 1):
        try:
            with build_http_client(
                timeout=req_timeout,
                proxy=proxy,
                follow_redirects=True,
                headers={"User-Agent": "CoAttend/0.1 (+https://github.com/GouQi12138/CoAttend)"},
            ) as client:
                with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    total_header = resp.headers.get("Content-Length")
                    total_bytes = (
                        int(total_header) if total_header and total_header.isdigit() else None
                    )
                    downloaded = 0
                    with open(tmp_path, "wb") as fh:
                        for chunk in resp.iter_bytes(chunk_size=65536):
                            fh.write(chunk)
                            downloaded += len(chunk)
                            if on_progress:
                                on_progress(downloaded, total_bytes)

            # Validate JSON before replacing cache
            with open(tmp_path, encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, (dict, list)):
                raise ValueError("Unexpected JSON structure from neurips.cc")
            os.replace(tmp_path, target)
            return target
        except (
            httpx.ConnectError,
            httpx.ConnectTimeout,
            httpx.ReadTimeout,
            httpx.RemoteProtocolError,
        ) as exc:
            last_exc = exc
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            if attempt < attempts:
                time.sleep(1.5 * attempt)
                continue
            raise ConnectionError(format_network_error(url, exc, proxy=proxy)) from exc
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

    assert last_exc is not None
    raise ConnectionError(format_network_error(url, last_exc, proxy=proxy)) from last_exc


def _extract_records(raw: object) -> list[dict]:
    if isinstance(raw, list):
        return [r for r in raw if isinstance(r, dict)]
    if isinstance(raw, dict):
        for key in ("results", "papers", "items", "data"):
            val = raw.get(key)
            if isinstance(val, list):
                return [r for r in val if isinstance(r, dict)]
    return []


class NeuripsPapersIndex:
    """In-memory author index built from NeurIPS public orals-posters JSON."""

    def __init__(
        self,
        authors: list[AuthorRecord],
        *,
        paper_count: int,
        location_counts: dict[str, int],
        year: int = 2026,
    ) -> None:
        self.year = year
        self.authors = authors
        self.paper_count = paper_count
        self.location_counts = location_counts

        self._by_norm_name: dict[str, list[AuthorRecord]] = defaultdict(list)
        self._by_collapsed: dict[str, list[AuthorRecord]] = defaultdict(list)
        self._by_sorted_tokens: dict[tuple[str, ...], list[AuthorRecord]] = defaultdict(list)
        self._by_first_last: dict[tuple[str, str], list[AuthorRecord]] = defaultdict(list)
        self._by_token: dict[str, list[AuthorRecord]] = defaultdict(list)

        for rec in authors:
            norm = normalize_name(rec.full_name)
            if not norm:
                continue
            self._by_norm_name[norm].append(rec)
            toks = name_tokens(norm)
            if toks:
                collapsed = "".join(toks)
                if len(collapsed) >= 6:
                    self._by_collapsed[collapsed].append(rec)
                    if len(toks) >= 2:
                        self._by_collapsed[toks[-1] + "".join(toks[:-1])].append(rec)
                        self._by_collapsed["".join(toks[1:]) + toks[0]].append(rec)
                self._by_sorted_tokens[tuple(sorted(toks))].append(rec)
                if len(toks) >= 2:
                    self._by_first_last[(toks[0], toks[-1])].append(rec)
                    self._by_first_last[(toks[-1], toks[0])].append(rec)
                for tok in set(toks):
                    if len(tok) >= 2:
                        self._by_token[tok].append(rec)

    @classmethod
    def from_file(
        cls,
        path: str | Path,
        *,
        year: int = 2026,
        locations: set[str] | None = None,
    ) -> NeuripsPapersIndex:
        p = Path(path)
        raw = json.loads(p.read_text(encoding="utf-8"))
        return cls.from_raw(raw, year=year, locations=locations)

    @classmethod
    def from_raw(
        cls,
        raw: object,
        *,
        year: int = 2026,
        locations: set[str] | None = None,
    ) -> NeuripsPapersIndex:
        loc_filter = (
            {loc.strip().lower() for loc in locations if loc.strip()} if locations else None
        )
        records = _extract_records(raw)

        authors_by_key: dict[str, AuthorRecord] = {}
        location_counts: dict[str, int] = defaultdict(int)
        kept_papers = 0

        for item in records:
            session = str(item.get("session") or "")
            room_name = str(item.get("room_name") or "")
            virtual_url = str(item.get("virtualsite_url") or "")
            loc = detect_location(session, room_name, virtual_url)
            location_counts[loc] += 1

            if loc_filter and loc.lower() not in loc_filter:
                continue

            kept_papers += 1
            paper_id = str(item.get("id") or "")
            title = str(item.get("name") or item.get("title") or "").strip()
            event_type = str(item.get("eventtype") or item.get("event_type") or "")
            decision = str(item.get("decision") or "")
            poster_pos = str(item.get("poster_position") or "")
            start_time = str(item.get("starttime") or "")
            paper_url = str(item.get("paper_url") or item.get("url") or "")
            full_virtual_url = (
                f"https://neurips.cc{virtual_url}"
                if virtual_url.startswith("/")
                else virtual_url
            )

            raw_authors = item.get("authors") or []
            if not isinstance(raw_authors, list):
                continue

            for auth in raw_authors:
                if isinstance(auth, dict):
                    full_name = html.unescape(
                        str(auth.get("fullname") or auth.get("name") or "")
                    ).strip()
                    institution = html.unescape(str(auth.get("institution") or "")).strip()
                    aid = auth.get("id")
                    aid_str = str(aid) if aid is not None else ""
                else:
                    full_name = html.unescape(str(auth)).strip()
                    institution = ""
                    aid_str = ""

                if not full_name:
                    continue

                norm_name = normalize_name(full_name)
                if not norm_name:
                    continue

                # Key by distinct NeurIPS author_id so homonyms (e.g. 22 distinct "Yang Liu"s)
                # are NOT merged into a single record.
                key = f"id:{aid_str}" if aid_str else f"name:{norm_name}|{institution.lower()}"

                rec = authors_by_key.get(key)
                if rec is None:
                    rec = AuthorRecord(
                        key=key,
                        full_name=full_name,
                        author_ids=[aid_str] if aid_str else [],
                        institutions=[institution] if institution else [],
                        locations=[loc] if loc != "Unknown" else [],
                        papers=[],
                    )
                    authors_by_key[key] = rec
                else:
                    if aid_str and aid_str not in rec.author_ids:
                        rec.author_ids.append(aid_str)
                    if institution and institution not in rec.institutions:
                        rec.institutions.append(institution)
                    if loc != "Unknown" and loc not in rec.locations:
                        rec.locations.append(loc)

                rec.papers.append(
                    PaperAppearance(
                        paper_id=paper_id,
                        title=title,
                        event_type=event_type,
                        decision=decision,
                        session=session,
                        location=loc,
                        room_name=room_name,
                        poster_position=poster_pos,
                        start_time=start_time,
                        paper_url=paper_url,
                        virtual_url=full_virtual_url,
                        author_name=full_name,
                        author_institution=institution,
                    )
                )

        return cls(
            list(authors_by_key.values()),
            paper_count=kept_papers,
            location_counts=dict(location_counts),
            year=year,
        )

    def find_candidates(
        self,
        contact_name: str,
        *,
        fuzzy: bool = True,
        min_name_score: float = 88.0,
    ) -> list[tuple[AuthorRecord, float, str]]:
        """Return matching AuthorRecords with (record, name_score, match_kind)."""
        norm = normalize_name(contact_name)
        if not norm:
            return []

        toks = name_tokens(norm)
        seen_keys: set[str] = set()
        pool: list[AuthorRecord] = []

        def _add(records: list[AuthorRecord]) -> None:
            for r in records:
                if r.key not in seen_keys:
                    seen_keys.add(r.key)
                    pool.append(r)

        _add(self._by_norm_name.get(norm, []))
        if toks:
            collapsed = "".join(toks)
            if len(collapsed) >= 6:
                _add(self._by_collapsed.get(collapsed, []))
            _add(self._by_sorted_tokens.get(tuple(sorted(toks)), []))
            if len(toks) >= 2:
                _add(self._by_first_last.get((toks[0], toks[-1]), []))
                _add(self._by_first_last.get((toks[-1], toks[0]), []))

        # Only broaden to token-level fuzzy candidates if exact/reordered/middle-name found nothing
        # or fuzzy is requested with distinctive tokens.
        if fuzzy and len(toks) >= 2:
            # Restrict fuzzy scan to records sharing first or last token to stay fast and accurate.
            for tok in (toks[0], toks[-1]):
                if len(tok) >= 3:
                    _add(self._by_token.get(tok, []))

        matches: list[tuple[AuthorRecord, float, str]] = []
        for rec in pool:
            score, kind = compare_names(contact_name, rec.full_name)
            if score >= min_name_score:
                matches.append((rec, score, kind))

        matches.sort(key=lambda x: (-x[1], -len(x[0].papers), x[0].full_name))
        return matches
