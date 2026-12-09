#!/usr/bin/env python3
"""Build a compact static NeurIPS author/paper JSON index for the CoAttend web app."""

from __future__ import annotations

import argparse
import gzip
import html
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from neurips_network_matcher.sources.neurips_papers import (
    detect_location,
    sync_papers_dataset,
)

_LOC_TO_CODE = {
    "Sydney": "S",
    "Atlanta": "A",
    "Paris": "P",
    "Virtual": "V",
}


def build_compact_index(raw: dict[str, Any] | list[Any], *, year: int = 2026) -> dict[str, Any]:
    records = raw.get("results", []) if isinstance(raw, dict) else raw
    if not isinstance(records, list):
        raise ValueError("Unexpected papers JSON shape")

    papers: list[list[Any]] = []
    loc_counts: Counter[str] = Counter()
    author_ids: set[str] = set()

    for item in records:
        if not isinstance(item, dict):
            continue
        session = str(item.get("session") or "")
        room_name = str(item.get("room_name") or "")
        virtual_url = str(item.get("virtualsite_url") or "")
        loc = detect_location(session, room_name, virtual_url)
        loc_counts[loc] += 1
        loc_code = _LOC_TO_CODE.get(loc, "")

        authors_compact: list[list[Any]] = []
        for a in item.get("authors") or []:
            if not isinstance(a, dict):
                continue
            fullname = html.unescape(str(a.get("fullname") or a.get("name") or "")).strip()
            if not fullname:
                continue
            aid = a.get("id")
            inst = html.unescape(str(a.get("institution") or "")).strip()
            if aid is not None:
                author_ids.add(str(aid))
            else:
                author_ids.add(f"{fullname.lower()}|{inst.lower()}")
            authors_compact.append([aid if aid is not None else "", fullname, inst])

        papers.append(
            [
                item.get("id") or "",
                html.unescape(str(item.get("name") or item.get("title") or "")).strip(),
                str(item.get("eventtype") or item.get("event_type") or ""),
                session,
                loc_code,
                str(item.get("poster_position") or ""),
                authors_compact,
            ]
        )

    return {
        "year": year,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "paper_count": len(papers),
        "author_count": len(author_ids),
        "locations": dict(loc_counts),
        "papers": papers,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build compact NeurIPS web index for GitHub Pages")
    parser.add_argument("--year", type=int, default=2026)
    parser.add_argument(
        "--input",
        default=None,
        help="Optional local neurips-<year>-orals-posters.json",
    )
    parser.add_argument("--cache-dir", default=".cache")
    parser.add_argument("--out-dir", default="docs/data")
    parser.add_argument("--force", action="store_true", help="Force re-download from neurips.cc")
    args = parser.parse_args(argv)

    src_path = (
        Path(args.input)
        if args.input
        else sync_papers_dataset(year=args.year, cache_dir=args.cache_dir, force=args.force)
    )
    raw = json.loads(src_path.read_text(encoding="utf-8"))
    compact = build_compact_index(raw, year=args.year)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"neurips-{args.year}.min.json"

    # Keep generated_at stable if papers payload did not change (avoids noisy daily commits)
    if out_file.exists():
        try:
            prev = json.loads(out_file.read_text(encoding="utf-8"))
            if prev.get("papers") == compact["papers"] and prev.get("year") == compact["year"]:
                print(f"No data changes in {out_file}; skipping write.")
                return 0
        except Exception:
            pass

    payload_bytes = json.dumps(compact, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    out_file.write_bytes(payload_bytes)
    gz_size = len(gzip.compress(payload_bytes, compresslevel=9))

    manifest = {
        "default_year": args.year,
        "datasets": [
            {
                "year": args.year,
                "label": f"NeurIPS {args.year}",
                "file": f"data/neurips-{args.year}.min.json",
                "paper_count": compact["paper_count"],
                "author_count": compact["author_count"],
                "locations": compact["locations"],
                "generated_at": compact["generated_at"],
            }
        ],
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        f"Wrote {out_file}: {compact['paper_count']} papers, {compact['author_count']} authors "
        f"({len(payload_bytes) / 1024 / 1024:.2f} MB raw, {gz_size / 1024 / 1024:.2f} MB gzip)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
