from __future__ import annotations

import csv
import html
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from .models import MatchResult

_SOURCE_LABELS = {
    ("app_directory", "paper_author"): "App + Paper",
    ("app_directory",): "App Directory",
    ("paper_author",): "Paper Author",
}


def format_source_label(sources: list[str]) -> str:
    return _SOURCE_LABELS.get(tuple(sources), ", ".join(sources))


def _serialize_match(m: MatchResult) -> dict[str, Any]:
    papers = []
    if m.author_match:
        for p in m.author_match.papers:
            papers.append(
                {
                    "paper_id": p.paper_id,
                    "title": p.title,
                    "event_type": p.event_type,
                    "decision": p.decision,
                    "session": p.session,
                    "location": p.location,
                    "room_name": p.room_name,
                    "poster_position": p.poster_position,
                    "start_time": p.start_time,
                    "paper_url": p.paper_url,
                    "virtual_url": p.virtual_url,
                }
            )
    return {
        "confidence": m.confidence,
        "match_sources": m.match_sources,
        "source_label": format_source_label(m.match_sources),
        "name_score": m.name_score,
        "name_match_kind": m.name_match_kind,
        "affiliation_score": m.affiliation_score,
        "affiliation_matched": m.affiliation_matched,
        "ambiguous_name": m.ambiguous_name,
        "reason": m.reason,
        "locations": m.locations,
        "contact": asdict(m.contact),
        "neurips_name": m.matched_name,
        "neurips_affiliations": m.matched_affiliations,
        "directory_match": asdict(m.directory_match) if m.directory_match else None,
        "papers": papers,
    }


def print_console_report(
    matches: list[MatchResult],
    *,
    total_contacts: int,
    sources_used: list[str],
    year: int = 2026,
    console: Console | None = None,
    max_rows: int = 50,
) -> None:
    con = console or Console()

    high = sum(1 for m in matches if m.confidence == "high")
    med = sum(1 for m in matches if m.confidence == "medium")
    low = sum(1 for m in matches if m.confidence == "low")

    con.print(
        f"\n[bold]NeurIPS {year} Intersection Summary[/bold] "
        f"(contacts scanned: {total_contacts}, sources: {', '.join(sources_used)})"
    )
    con.print(
        f"  Matched: [bold green]{len(matches)}[/bold green] "
        f"([green]{high} high[/green], [yellow]{med} medium[/yellow], [dim]{low} low[/dim])\n"
    )

    if not matches:
        con.print("[yellow]No matching contacts found.[/yellow]")
        return

    table = Table(show_lines=False, header_style="bold cyan")
    table.add_column("Conf", width=6)
    table.add_column("Source", width=13)
    table.add_column("Contact", style="bold")
    table.add_column("Contact Company")
    table.add_column("NeurIPS Match")
    table.add_column("Site")
    table.add_column("Details / Papers")

    conf_style = {"high": "bold green", "medium": "yellow", "low": "dim"}

    for m in matches[:max_rows]:
        affs = "; ".join(m.matched_affiliations[:2])
        neurips_cell = m.matched_name
        if affs:
            neurips_cell = f"{m.matched_name}\n[dim]{affs}[/dim]"

        details_parts: list[str] = []
        if m.author_match and m.author_match.papers:
            first_p = m.author_match.papers[0]
            badge = f"[{first_p.event_type}] " if first_p.event_type else ""
            pos = f" ({first_p.poster_position})" if first_p.poster_position else ""
            title = first_p.title[:70] + ("..." if len(first_p.title) > 70 else "")
            details_parts.append(f"{badge}{title}{pos}")
            if len(m.author_match.papers) > 1:
                details_parts.append(f"+{len(m.author_match.papers) - 1} more paper(s)")
        elif m.directory_match and m.directory_match.country:
            details_parts.append(f"Country: {m.directory_match.country}")
        if m.ambiguous_name:
            details_parts.append("[yellow]common name; verify[/yellow]")

        contact_cell = m.contact.full_name
        if m.contact.position:
            contact_cell = f"{m.contact.full_name}\n[dim]{m.contact.position[:45]}[/dim]"

        table.add_row(
            f"[{conf_style[m.confidence]}]{m.confidence.upper()}[/{conf_style[m.confidence]}]",
            format_source_label(m.match_sources),
            contact_cell,
            m.contact.company,
            neurips_cell,
            ", ".join(m.locations) or (m.directory_match.country if m.directory_match else ""),
            "\n".join(details_parts) or m.reason,
        )

    con.print(table)
    if len(matches) > max_rows:
        con.print(
            f"[dim]... showing top {max_rows} of {len(matches)} matches. "
            f"Use --out / --html / --json to export all results.[/dim]"
        )


def write_csv_report(matches: list[MatchResult], output_path: str | Path) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "confidence",
        "source",
        "contact_name",
        "contact_company",
        "contact_position",
        "contact_profile_url",
        "contact_email",
        "neurips_name",
        "neurips_affiliations",
        "locations",
        "paper_count",
        "papers_summary",
        "paper_links",
        "name_score",
        "affiliation_score",
        "ambiguous_name",
        "reason",
    ]
    # utf-8-sig ensures Excel on Windows displays accented & CJK names cleanly.
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for m in matches:
            papers = m.author_match.papers if m.author_match else []
            paper_summaries = [
                f"{p.title} [{p.session}{' ' + p.poster_position if p.poster_position else ''}]"
                for p in papers
            ]
            paper_links = [
                p.virtual_url or p.paper_url
                for p in papers
                if p.virtual_url or p.paper_url
            ]
            writer.writerow(
                {
                    "confidence": m.confidence,
                    "source": format_source_label(m.match_sources),
                    "contact_name": m.contact.full_name,
                    "contact_company": m.contact.company,
                    "contact_position": m.contact.position,
                    "contact_profile_url": m.contact.profile_url,
                    "contact_email": m.contact.email,
                    "neurips_name": m.matched_name,
                    "neurips_affiliations": " | ".join(m.matched_affiliations),
                    "locations": ", ".join(m.locations),
                    "paper_count": len(papers),
                    "papers_summary": " ; ".join(paper_summaries),
                    "paper_links": " ; ".join(paper_links),
                    "name_score": m.name_score,
                    "affiliation_score": m.affiliation_score,
                    "ambiguous_name": m.ambiguous_name,
                    "reason": m.reason,
                }
            )
    return path


def write_json_report(
    matches: list[MatchResult],
    output_path: str | Path,
    *,
    metadata: dict[str, Any] | None = None,
) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "metadata": metadata or {},
        "total_matches": len(matches),
        "matches": [_serialize_match(m) for m in matches],
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def write_html_report(
    matches: list[MatchResult],
    output_path: str | Path,
    *,
    year: int = 2026,
    total_contacts: int = 0,
    sources_used: list[str] | None = None,
) -> Path:
    """Write a self-contained, offline interactive HTML report with search & filters."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    high = sum(1 for m in matches if m.confidence == "high")
    med = sum(1 for m in matches if m.confidence == "medium")
    low = sum(1 for m in matches if m.confidence == "low")
    src_text = html.escape(", ".join(sources_used or []))

    rows_html: list[str] = []
    for m in matches:
        esc = html.escape
        conf = m.confidence
        src_label = format_source_label(m.match_sources)
        locs = m.locations
        locs_attr = ",".join(loc.lower() for loc in locs)
        src_attr = ",".join(m.match_sources)

        contact_name_html = esc(m.contact.full_name)
        if m.contact.profile_url and m.contact.profile_url.startswith(("http://", "https://")):
            contact_name_html = (
                f'<a href="{esc(m.contact.profile_url)}" target="_blank" rel="noopener">'
                f"{contact_name_html}</a>"
            )
        pos_html = f'<div class="sub">{esc(m.contact.position)}</div>' if m.contact.position else ""

        affs_html = (
            f'<div class="sub">{esc(" | ".join(m.matched_affiliations))}</div>'
            if m.matched_affiliations
            else ""
        )

        papers_html_parts: list[str] = []
        if m.author_match:
            for p in m.author_match.papers:
                link = p.virtual_url or p.paper_url
                t_html = esc(p.title)
                if link and link.startswith(("http://", "https://")):
                    t_html = f'<a href="{esc(link)}" target="_blank" rel="noopener">{t_html}</a>'
                meta = " · ".join(
                    part for part in (p.event_type, p.session, p.poster_position) if part
                )
                papers_html_parts.append(
                    f'<div class="paper">{t_html}'
                    + (f'<div class="sub">{esc(meta)}</div>' if meta else "")
                    + "</div>"
                )
        if not papers_html_parts:
            papers_html_parts.append(f'<div class="sub">{esc(m.reason)}</div>')

        search_blob = " ".join(
            [
                m.contact.full_name,
                m.contact.company,
                m.contact.position,
                m.matched_name,
                " ".join(m.matched_affiliations),
                " ".join(locs),
                " ".join(p.title for p in (m.author_match.papers if m.author_match else [])),
            ]
        ).lower()

        site_cell = ", ".join(locs) or (
            m.directory_match.country if m.directory_match else ""
        )
        rows_html.append(
            f'<tr data-conf="{conf}" data-src="{esc(src_attr)}" '
            f'data-loc="{esc(locs_attr)}" data-q="{esc(search_blob)}">'
            f'<td><span class="badge badge-{conf}">{conf.upper()}</span></td>'
            f'<td><span class="pill">{esc(src_label)}</span></td>'
            f"<td><strong>{contact_name_html}</strong>{pos_html}</td>"
            f"<td>{esc(m.contact.company)}</td>"
            f"<td><strong>{esc(m.matched_name)}</strong>{affs_html}</td>"
            f"<td>{esc(site_cell)}</td>"
            f"<td>{''.join(papers_html_parts)}</td>"
            f"</tr>"
        )

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CoAttend · NeurIPS {year} Network Intersection Report</title>
<style>
  :root {{
    --bg:#0f172a; --card:#1e293b; --text:#e2e8f0;
    --muted:#94a3b8; --border:#334155; --accent:#38bdf8;
  }}
  * {{ box-sizing:border-box; }}
  body {{
    margin:0; padding:24px; background:var(--bg); color:var(--text);
    font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
  }}
  .wrap {{ max-width:1400px; margin:0 auto; }}
  .topbar {{
    display:flex; justify-content:space-between;
    align-items:flex-start; gap:16px; flex-wrap:wrap;
  }}
  h1 {{ margin:0 0 6px; font-size:24px; }}
  .tagline {{ color:var(--accent); font-size:13px; font-weight:500; margin-bottom:6px; }}
  .meta {{ color:var(--muted); font-size:14px; margin-bottom:20px; }}
  .lang-btn {{
    background:var(--card); color:var(--text); border:1px solid var(--border);
    border-radius:8px; padding:6px 12px; font-size:13px; cursor:pointer;
  }}
  .lang-btn:hover {{ border-color:var(--accent); color:var(--accent); }}
  .stats {{ display:flex; gap:12px; flex-wrap:wrap; margin-bottom:18px; }}
  .stat {{
    background:var(--card); border:1px solid var(--border);
    border-radius:10px; padding:12px 18px; min-width:130px;
  }}
  .stat .num {{ font-size:22px; font-weight:700; }}
  .stat .lbl {{ font-size:12px; color:var(--muted); }}
  .controls {{ display:flex; gap:10px; flex-wrap:wrap; margin-bottom:16px; align-items:center; }}
  input[type=search], select {{
    background:var(--card); color:var(--text); border:1px solid var(--border);
    border-radius:8px; padding:8px 12px; font-size:14px;
  }}
  input[type=search] {{ min-width:280px; flex:1; }}
  table {{
    width:100%; border-collapse:collapse; background:var(--card);
    border-radius:10px; overflow:hidden; font-size:14px;
  }}
  th, td {{
    padding:10px 12px; text-align:left;
    border-bottom:1px solid var(--border); vertical-align:top;
  }}
  th {{
    background:#0b1220; color:var(--muted); font-weight:600;
    font-size:12px; text-transform:uppercase; letter-spacing:.04em;
  }}
  tr:hover td {{ background:rgba(56,189,248,.06); }}
  a {{ color:var(--accent); text-decoration:none; }}
  a:hover {{ text-decoration:underline; }}
  .sub {{ color:var(--muted); font-size:12px; margin-top:3px; }}
  .paper {{ margin-bottom:6px; }}
  .badge {{
    display:inline-block; padding:2px 8px; border-radius:999px;
    font-size:11px; font-weight:700;
  }}
  .badge-high {{ background:#14532d; color:#86efac; }}
  .badge-medium {{ background:#713f12; color:#fde047; }}
  .badge-low {{ background:#334155; color:#cbd5e1; }}
  .pill {{
    display:inline-block; padding:2px 8px; border-radius:6px;
    background:#1e3a5f; color:#93c5fd; font-size:12px; white-space:nowrap;
  }}
  .count-note {{ color:var(--muted); font-size:13px; margin-left:auto; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div>
      <h1 id="title">CoAttend · NeurIPS {year} — Contact Intersection Report</h1>
      <div class="tagline" id="tagline">
        Co-Attention for AI conferences — engineered serendipity, 100% local.
      </div>
      <div class="meta" id="meta" data-total="{total_contacts}" data-src="{src_text}">
        Contacts scanned: {total_contacts} · Sources: {src_text}
      </div>
    </div>
    <button class="lang-btn" id="langToggle" type="button">中文 / EN</button>
  </div>
  <div class="stats">
    <div class="stat">
      <div class="num">{len(matches)}</div>
      <div class="lbl" data-i18n="stat_total">Total Matches</div>
    </div>
    <div class="stat">
      <div class="num" style="color:#86efac">{high}</div>
      <div class="lbl" data-i18n="stat_high">High Confidence</div>
    </div>
    <div class="stat">
      <div class="num" style="color:#fde047">{med}</div>
      <div class="lbl" data-i18n="stat_med">Medium Confidence</div>
    </div>
    <div class="stat">
      <div class="num" style="color:#cbd5e1">{low}</div>
      <div class="lbl" data-i18n="stat_low">Low / Ambiguous</div>
    </div>
  </div>
  <div class="controls">
    <input id="q" type="search" placeholder="Search name, company, affiliation, paper title...">
    <select id="conf">
      <option value="" data-i18n="conf_all">All confidence</option>
      <option value="high" data-i18n="conf_high">High only</option>
      <option value="medium" data-i18n="conf_med">Medium only</option>
      <option value="low" data-i18n="conf_low">Low only</option>
    </select>
    <select id="src">
      <option value="" data-i18n="src_all">All sources</option>
      <option value="app_directory" data-i18n="src_dir">App Directory</option>
      <option value="paper_author" data-i18n="src_paper">Paper Authors</option>
    </select>
    <select id="loc">
      <option value="" data-i18n="loc_all">All sites</option>
      <option value="sydney">Sydney</option>
      <option value="atlanta">Atlanta</option>
      <option value="paris">Paris</option>
      <option value="virtual">Virtual</option>
    </select>
    <span class="count-note" id="shown"></span>
  </div>
  <table>
    <thead>
      <tr>
        <th data-i18n="th_conf">Conf</th>
        <th data-i18n="th_src">Source</th>
        <th data-i18n="th_contact">Contact</th>
        <th data-i18n="th_company">Company</th>
        <th data-i18n="th_match">NeurIPS Match</th>
        <th data-i18n="th_site">Site</th>
        <th data-i18n="th_papers">Papers / Notes</th>
      </tr>
    </thead>
    <tbody id="rows">
      {''.join(rows_html)}
    </tbody>
  </table>
</div>
<script>
const rows = Array.from(document.querySelectorAll('#rows tr'));
const qEl = document.getElementById('q');
const confEl = document.getElementById('conf');
const srcEl = document.getElementById('src');
const locEl = document.getElementById('loc');
const shownEl = document.getElementById('shown');
const titleEl = document.getElementById('title');
const taglineEl = document.getElementById('tagline');
const metaEl = document.getElementById('meta');
const langBtn = document.getElementById('langToggle');
let lang = 'en';
const dict = {{
  en: {{
    title: 'CoAttend · NeurIPS {year} — Contact Intersection Report',
    tagline: 'Co-Attention for AI conferences — engineered serendipity, 100% local.',
    meta: (t, s) => `Contacts scanned: ${{t}} · Sources: ${{s}}`,
    placeholder: 'Search name, company, affiliation, paper title...',
    stat_total: 'Total Matches',
    stat_high: 'High Confidence',
    stat_med: 'Medium Confidence',
    stat_low: 'Low / Ambiguous',
    conf_all: 'All confidence',
    conf_high: 'High only',
    conf_med: 'Medium only',
    conf_low: 'Low only',
    src_all: 'All sources', src_dir: 'App Directory', src_paper: 'Paper Authors',
    loc_all: 'All sites',
    th_conf: 'Conf', th_src: 'Source', th_contact: 'Contact', th_company: 'Company',
    th_match: 'NeurIPS Match', th_site: 'Site', th_papers: 'Papers / Notes',
    showing: (n, total) => `Showing ${{n}} / ${{total}}`
  }},
  zh: {{
    title: 'CoAttend · NeurIPS {year} — 参会人脉交集报告',
    tagline: '顶会里的 Co-Attention —— 把“偶遇”变成确定性，100% 纯本地运行。',
    meta: (t, s) => `已扫描联系人：${{t}} · 数据源：${{s}}`,
    placeholder: '搜索姓名、公司、机构、论文标题...',
    stat_total: '匹配总数',
    stat_high: '高置信度 (High)',
    stat_med: '中置信度 (Medium)',
    stat_low: '低 / 待核实 (Low)',
    conf_all: '全部置信度',
    conf_high: '仅高置信度',
    conf_med: '仅中置信度',
    conf_low: '仅低置信度',
    src_all: '全部来源', src_dir: 'App 参会名录', src_paper: '论文作者库',
    loc_all: '全部会场',
    th_conf: '置信度', th_src: '来源', th_contact: '联系人', th_company: '所在公司',
    th_match: 'NeurIPS 匹配结果', th_site: '会场', th_papers: '论文 / 展位详情',
    showing: (n, total) => `显示 ${{n}} / 共 ${{total}} 条`
  }}
}};
function apply() {{
  const q = qEl.value.trim().toLowerCase();
  const c = confEl.value;
  const s = srcEl.value;
  const l = locEl.value;
  let n = 0;
  for (const r of rows) {{
    const ok = (!q || r.dataset.q.includes(q))
      && (!c || r.dataset.conf === c)
      && (!s || r.dataset.src.split(',').includes(s))
      && (!l || r.dataset.loc.split(',').includes(l));
    r.style.display = ok ? '' : 'none';
    if (ok) n++;
  }}
  shownEl.textContent = dict[lang].showing(n, rows.length);
}}
function setLang(next) {{
  lang = next;
  const d = dict[lang];
  document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
  titleEl.textContent = d.title;
  taglineEl.textContent = d.tagline;
  metaEl.textContent = d.meta(metaEl.dataset.total, metaEl.dataset.src);
  qEl.placeholder = d.placeholder;
  document.querySelectorAll('[data-i18n]').forEach(el => {{
    const k = el.getAttribute('data-i18n');
    if (d[k]) el.textContent = d[k];
  }});
  apply();
}}
langBtn.addEventListener('click', () => setLang(lang === 'en' ? 'zh' : 'en'));
[qEl, confEl, srcEl, locEl].forEach(el => el.addEventListener('input', apply));
apply();
</script>
</body>
</html>
"""
    path.write_text(doc, encoding="utf-8")
    return path
