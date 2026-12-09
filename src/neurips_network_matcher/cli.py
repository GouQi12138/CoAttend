from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

from rich.console import Console
from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn, TransferSpeedColumn

from .contacts import load_contacts
from .matcher import MatchOptions, match_contacts
from .report import (
    print_console_report,
    write_csv_report,
    write_html_report,
    write_json_report,
)
from .sources.linkedin_browser import (
    fetch_linkedin_connections_via_browser,
    write_linkedin_connections_csv,
)
from .sources.neurips_directory import (
    AlgoliaDirectoryClient,
    fetch_token_bundle_via_session_cookie,
    fetch_token_bundle_via_web_login,
    load_algolia_config,
)
from .sources.neurips_papers import NeuripsPapersIndex, sync_papers_dataset

_CONF_RANK = {"high": 0, "medium": 1, "low": 2}


def _cmd_sync_papers(args: argparse.Namespace, console: Console) -> int:
    with Progress(
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        console=console,
    ) as progress:
        task_id = progress.add_task(f"Downloading NeurIPS {args.year} papers JSON", total=None)

        def on_prog(done: int, total: int | None) -> None:
            progress.update(task_id, completed=done, total=total)

        path = sync_papers_dataset(
            year=args.year,
            cache_dir=args.cache_dir,
            force=args.force,
            on_progress=on_prog,
            proxy=args.proxy,
        )

    idx = NeuripsPapersIndex.from_file(path, year=args.year)
    console.print(f"[green]Ready:[/green] {path}")
    console.print(
        f"  Papers: {idx.paper_count} | Unique authors: {len(idx.authors)} | "
        f"Sites: {idx.location_counts}"
    )
    return 0


def _cmd_check_auth(args: argparse.Namespace, console: Console) -> int:
    try:
        cfg = load_algolia_config(args.bundle)
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        return 1

    if not cfg.configured:
        console.print(
            "[yellow]No NeurIPS App Algolia credentials found.[/yellow]\n"
            "Set NEURIPS_BUNDLE_FILE=./bundle.json (or pass --bundle) to enable App attendee "
            "directory matching. Public paper-author matching works without credentials."
        )
        return 1

    console.print(
        f"Loaded Algolia config: app_id=[bold]{cfg.app_id}[/bold], "
        f"index=[bold]{cfg.attendees_index}[/bold]"
        + (f", conference={cfg.conference_id}" if cfg.conference_id else "")
    )
    with AlgoliaDirectoryClient(cfg, proxy=args.proxy) as client:
        total = client.total_visible()
        console.print(
            f"[green]Verified live:[/green] {total:,} visible attendees in '{cfg.attendees_index}'."
        )
    return 0


def _cmd_login_web(args: argparse.Namespace, console: Console) -> int:
    if args.sessionid:
        console.print("Requesting mobile token bundle with provided neurips.cc session cookie...")
        bundle, msg = fetch_token_bundle_via_session_cookie(
            args.sessionid,
            csrftoken=args.csrftoken or "",
            email=args.email or "",
            proxy=args.proxy,
        )
    else:
        email = args.email or input("NeurIPS account email: ").strip()
        password = getpass.getpass("NeurIPS account password: ")
        if not email or not password:
            console.print("[red]Email and password are required.[/red]")
            return 1

        console.print("Signing in to neurips.cc and requesting mobile token bundle...")
        bundle, msg = fetch_token_bundle_via_web_login(email, password, proxy=args.proxy)

    if bundle is None:
        console.print(f"[yellow]{msg}[/yellow]")
        console.print(
            "\nIf neurips.cc requires the mobile app sign-in flow rather than a web session, "
            "capture the JSON response of "
            "[bold]POST https://neurips.cc/api/mobile/request-tokens/[/bold] once via "
            "mitmproxy/Proxyman from your own NeurIPS app sign-in and save it as bundle.json."
        )
        return 2

    out_path = Path(args.out)
    out_path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    try:
        os.chmod(out_path, 0o600)
    except OSError:
        pass
    console.print(f"[green]{msg}[/green]")
    console.print(f"Saved token bundle to [bold]{out_path}[/bold] (keep this file private).")
    return 0


def _cmd_fetch_linkedin(args: argparse.Namespace, console: Console) -> int:
    console.print(
        "[yellow]Notice:[/yellow] This opens your local browser on your own LinkedIn session "
        "and passively collects connections as the page scrolls. Use responsibly for your own "
        "account only."
    )

    with Progress(
        TextColumn("[bold cyan]{task.description}"),
        BarColumn(),
        TextColumn("{task.completed}/{task.total}"),
        console=console,
        transient=True,
    ) as progress:
        task_id = progress.add_task("Collecting LinkedIn connections", total=None)

        def on_status(msg: str) -> None:
            progress.console.print(f"  {msg}")

        def on_prog(done: int, total: int | None) -> None:
            progress.update(task_id, completed=done, total=total)

        connections = fetch_linkedin_connections_via_browser(
            profile_dir=args.profile_dir,
            browser=args.browser,
            cdp_url=args.cdp_url,
            max_connections=args.max_connections,
            scroll_delay=args.scroll_delay,
            login_timeout_s=args.login_timeout,
            on_status=on_status,
            on_progress=on_prog,
        )

    if not connections:
        console.print("[yellow]No connections were extracted.[/yellow]")
        return 1

    out_path = write_linkedin_connections_csv(connections, args.out)
    with_company = sum(1 for c in connections if c.company)
    console.print(
        f"[green]Saved {len(connections)} LinkedIn connections[/green] to [bold]{out_path}[/bold] "
        f"({with_company} with company extracted from headline)."
    )
    console.print(
        f"Next step: [bold]neurips-match match --contacts {out_path} "
        f"--bundle bundle.json --out output/matches.csv --html output/report.html[/bold]"
    )
    return 0


def _cmd_match(args: argparse.Namespace, console: Console) -> int:
    contacts = load_contacts(args.contacts)
    if args.company_filter:
        needle = args.company_filter.lower()
        contacts = [
            c
            for c in contacts
            if needle in c.company.lower() or needle in c.position.lower()
        ]
    if args.max_contacts and args.max_contacts > 0:
        contacts = contacts[: args.max_contacts]

    if not contacts:
        console.print("[yellow]No contacts loaded after filtering.[/yellow]")
        return 0

    console.print(f"Loaded [bold]{len(contacts)}[/bold] unique contacts from {args.contacts}")

    use_papers = args.source in ("auto", "both", "papers")
    use_dir = args.source in ("auto", "both", "directory")

    cache_dir = Path(args.cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)

    loc_set = (
        {loc.strip() for loc in args.location.split(",") if loc.strip()}
        if args.location
        else None
    )

    papers_index: NeuripsPapersIndex | None = None
    if use_papers:
        if args.papers_file:
            papers_path = Path(args.papers_file)
            if not papers_path.exists():
                console.print(f"[red]Papers file not found: {papers_path}[/red]")
                return 1
        else:
            with Progress(
                TextColumn("[bold blue]{task.description}"),
                BarColumn(),
                DownloadColumn(),
                TransferSpeedColumn(),
                console=console,
                transient=True,
            ) as progress:
                task_id = progress.add_task(
                    f"Loading NeurIPS {args.year} papers dataset", total=None
                )

                def on_dl(done: int, total: int | None) -> None:
                    progress.update(task_id, completed=done, total=total)

                papers_path = sync_papers_dataset(
                    year=args.year,
                    cache_dir=cache_dir,
                    force=args.refresh_papers,
                    on_progress=on_dl,
                    proxy=args.proxy,
                )

        papers_index = NeuripsPapersIndex.from_file(papers_path, year=args.year, locations=loc_set)
        console.print(
            f"Indexed [bold]{papers_index.paper_count:,}[/bold] papers / "
            f"[bold]{len(papers_index.authors):,}[/bold] unique authors"
            + (f" (locations: {', '.join(sorted(loc_set))})" if loc_set else "")
        )

    dir_client: AlgoliaDirectoryClient | None = None
    if use_dir:
        try:
            cfg = load_algolia_config(args.bundle, min_interval=args.min_interval)
        except FileNotFoundError as exc:
            console.print(f"[red]{exc}[/red]")
            return 1

        if cfg.configured:
            algolia_cache = cache_dir / f"algolia-attendees-{args.year}.json"
            dir_client = AlgoliaDirectoryClient(
                cfg, cache_path=algolia_cache, proxy=args.proxy
            )
            console.print(
                f"App Directory enabled ([bold]{cfg.attendees_index}[/bold], "
                f"rate limit: {cfg.min_interval}s, cache: {algolia_cache})"
            )
        elif args.source in ("directory", "both"):
            console.print(
                "[red]App Directory requested, but no Algolia credentials found.[/red]\n"
                "Provide --bundle bundle.json or set NEURIPS_ALGOLIA_ATTENDEES_KEY."
            )
            return 1
        else:
            console.print(
                "[dim]App Directory credentials not provided — running in public "
                "paper-author mode. Pass --bundle bundle.json to also match registered "
                "NeurIPS App attendees.[/dim]"
            )

    sources_used: list[str] = []
    if dir_client is not None:
        sources_used.append("App Directory (Algolia)")
    if papers_index is not None:
        sources_used.append(f"NeurIPS {args.year} Paper Authors")

    opts = MatchOptions(
        min_name_score=args.min_name_score,
        fuzzy_papers=not args.exact_only,
        include_low=args.min_confidence == "low",
        locations=loc_set,
    )

    try:
        # Batch-prefetch uncached contacts in chunks of 30 to cut latency and save progress.
        if dir_client is not None and contacts:
            with Progress(
                TextColumn("[bold cyan]{task.description}"),
                BarColumn(),
                TextColumn("{task.completed}/{task.total}"),
                console=console,
                transient=True,
            ) as progress:
                task_id = progress.add_task(
                    "Querying NeurIPS App Directory (batched)", total=len(contacts)
                )

                def on_prefetch(done: int, total_uncached: int) -> None:
                    progress.update(
                        task_id,
                        completed=done,
                        total=max(total_uncached, 1),
                    )

                dir_client.prefetch_people(
                    [c.full_name for c in contacts],
                    limit=20,
                    batch_size=30,
                    on_progress=on_prefetch,
                )

        with Progress(
            TextColumn("[bold cyan]{task.description}"),
            BarColumn(),
            TextColumn("{task.completed}/{task.total}"),
            console=console,
            transient=True,
        ) as progress:
            task_id = progress.add_task("Matching contacts", total=len(contacts))

            def on_match_prog(done: int, total: int, _contact: object) -> None:
                progress.update(task_id, completed=done, total=total)

            matches = match_contacts(
                contacts,
                papers_index=papers_index,
                directory_client=dir_client,
                options=opts,
                on_progress=on_match_prog,
            )
    finally:
        if dir_client is not None:
            console.print(
                f"[dim]Algolia queries: {dir_client.live_requests} live, "
                f"{dir_client.cache_hits} cached[/dim]"
            )
            dir_client.close()

    # Apply min_confidence filter
    max_rank = _CONF_RANK[args.min_confidence]
    matches = [m for m in matches if _CONF_RANK[m.confidence] <= max_rank]

    print_console_report(
        matches,
        total_contacts=len(contacts),
        sources_used=sources_used,
        year=args.year,
        console=console,
        max_rows=args.max_display,
    )

    if args.out:
        p = write_csv_report(matches, args.out)
        console.print(f"[green]Saved CSV:[/green] {p}")
    if args.json:
        p = write_json_report(
            matches,
            args.json,
            metadata={
                "year": args.year,
                "contacts_scanned": len(contacts),
                "sources": sources_used,
                "location_filter": args.location or "all",
            },
        )
        console.print(f"[green]Saved JSON:[/green] {p}")
    if args.html:
        p = write_html_report(
            matches,
            args.html,
            year=args.year,
            total_contacts=len(contacts),
            sources_used=sources_used,
        )
        console.print(f"[green]Saved HTML report:[/green] {p}")

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="neurips-match",
        description=(
            "Find the intersection between your contacts (LinkedIn/CSV/etc.) "
            "and NeurIPS attendees & authors."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # match
    p_match = sub.add_parser(
        "match", help="Intersect a contacts file with NeurIPS attendees/authors."
    )
    p_match.add_argument(
        "--contacts",
        "-c",
        required=True,
        help="Path to LinkedIn Connections.csv, generic CSV, JSON, or TXT.",
    )
    p_match.add_argument(
        "--bundle",
        "-b",
        default=None,
        help="Path to NeurIPS App token bundle JSON (from request-tokens).",
    )
    p_match.add_argument(
        "--source",
        choices=["auto", "both", "directory", "papers"],
        default="auto",
        help="Data sources to match (default: auto = papers + directory if configured).",
    )
    p_match.add_argument("--year", type=int, default=2026, help="NeurIPS year (default: 2026).")
    p_match.add_argument(
        "--location",
        default=None,
        help="Filter attendees & papers by site, comma-separated (sydney, atlanta, paris).",
    )
    p_match.add_argument(
        "--papers-file",
        default=None,
        help="Optional local path to neurips-<year>-orals-posters.json (skips download).",
    )
    p_match.add_argument(
        "--refresh-papers",
        action="store_true",
        help="Force re-download of papers JSON.",
    )
    p_match.add_argument(
        "--min-confidence",
        choices=["high", "medium", "low"],
        default="low",
        help="Lowest confidence tier to include in output (default: low).",
    )
    p_match.add_argument(
        "--min-name-score",
        type=float,
        default=88.0,
        help="Minimum name similarity score 0-100 (default: 88).",
    )
    p_match.add_argument(
        "--exact-only",
        action="store_true",
        help="Disable fuzzy name fallback for papers.",
    )
    p_match.add_argument(
        "--company-filter",
        default=None,
        help="Only scan contacts whose company/title contains this substring.",
    )
    p_match.add_argument(
        "--max-contacts",
        type=int,
        default=0,
        help="Limit number of contacts scanned (0 = no limit).",
    )
    p_match.add_argument(
        "--min-interval",
        type=float,
        default=None,
        help="Seconds between live Algolia requests (default: 0.2).",
    )
    p_match.add_argument(
        "--cache-dir",
        default=".cache",
        help="Directory for local caches (default: .cache).",
    )
    p_match.add_argument(
        "--proxy",
        default=None,
        help="Optional HTTP/HTTPS proxy URL (defaults to env/system proxy).",
    )
    p_match.add_argument("--out", "-o", default=None, help="Export matches to CSV file.")
    p_match.add_argument("--json", default=None, help="Export matches to JSON file.")
    p_match.add_argument("--html", default=None, help="Export interactive offline HTML report.")
    p_match.add_argument(
        "--max-display", type=int, default=50, help="Max rows printed to terminal."
    )

    # sync-papers
    p_sync = sub.add_parser(
        "sync-papers", help="Download and cache the public NeurIPS papers JSON."
    )
    p_sync.add_argument("--year", type=int, default=2026, help="NeurIPS year (default: 2026).")
    p_sync.add_argument("--cache-dir", default=".cache", help="Cache directory (default: .cache).")
    p_sync.add_argument("--force", action="store_true", help="Force re-download even if cached.")
    p_sync.add_argument(
        "--proxy",
        default=None,
        help="Optional HTTP/HTTPS proxy URL (defaults to env/system proxy).",
    )

    # check-auth
    p_auth = sub.add_parser(
        "check-auth",
        help="Verify NeurIPS App Algolia attendee directory credentials.",
    )
    p_auth.add_argument("--bundle", "-b", default=None, help="Path to bundle.json.")
    p_auth.add_argument(
        "--proxy",
        default=None,
        help="Optional HTTP/HTTPS proxy URL (defaults to env/system proxy).",
    )

    # login-web
    p_login = sub.add_parser(
        "login-web",
        help="Try signing into neurips.cc to fetch the mobile token bundle directly.",
    )
    p_login.add_argument("--email", default=None, help="NeurIPS account email.")
    p_login.add_argument(
        "--sessionid",
        default=None,
        help="Optional browser neurips.cc sessionid cookie (skips password login).",
    )
    p_login.add_argument(
        "--csrftoken",
        default=None,
        help="Optional browser neurips.cc csrftoken cookie (used with --sessionid).",
    )
    p_login.add_argument(
        "--proxy",
        default=None,
        help="Optional HTTP/HTTPS proxy URL (defaults to env/system proxy).",
    )
    p_login.add_argument(
        "--out",
        default="bundle.json",
        help="Where to save bundle JSON (default: bundle.json).",
    )

    # fetch-linkedin
    p_li = sub.add_parser(
        "fetch-linkedin",
        help="Open local Chrome/Edge on LinkedIn Connections and export to Connections.csv.",
    )
    p_li.add_argument(
        "--out",
        "-o",
        default="Connections.csv",
        help="Output CSV path (default: Connections.csv).",
    )
    p_li.add_argument(
        "--browser",
        default="auto",
        help="Browser to launch: auto, edge, chrome, or full executable path (default: auto).",
    )
    p_li.add_argument(
        "--profile-dir",
        default=".cache/linkedin-browser-profile",
        help="Persistent browser profile dir so login is saved locally.",
    )
    p_li.add_argument(
        "--cdp-url",
        default=None,
        help="Attach to an already-running browser CDP endpoint (e.g. http://127.0.0.1:9222).",
    )
    p_li.add_argument(
        "--max-connections",
        type=int,
        default=0,
        help="Stop after collecting N connections (0 = all).",
    )
    p_li.add_argument(
        "--scroll-delay",
        type=float,
        default=1.6,
        help="Average pause in seconds between scroll steps (default: 1.6).",
    )
    p_li.add_argument(
        "--login-timeout",
        type=float,
        default=300.0,
        help="Seconds to wait for interactive LinkedIn sign-in (default: 300).",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    console = Console()

    try:
        if args.command == "sync-papers":
            return _cmd_sync_papers(args, console)
        if args.command == "check-auth":
            return _cmd_check_auth(args, console)
        if args.command == "login-web":
            return _cmd_login_web(args, console)
        if args.command == "fetch-linkedin":
            return _cmd_fetch_linkedin(args, console)
        if args.command == "match":
            return _cmd_match(args, console)
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted.[/yellow]")
        return 130
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
        console.print(f"[red]Error:[/red] {detail}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
