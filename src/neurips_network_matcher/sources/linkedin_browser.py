from __future__ import annotations

import asyncio
import base64
import csv
import json
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import httpx
import websockets

from ..normalize import extract_company_from_headline

LINKEDIN_CONNECTIONS_URL = "https://www.linkedin.com/mynetwork/invite-connect/connections/"


@dataclass
class LinkedInConnection:
    slug: str
    full_name: str
    first_name: str = ""
    last_name: str = ""
    profile_url: str = ""
    headline: str = ""
    company: str = ""
    connected_on: str = ""
    from_network: bool = False


def normalize_profile_slug(raw_url_or_slug: str) -> str:
    if not raw_url_or_slug:
        return ""
    text = raw_url_or_slug.strip()
    if "/in/" in text:
        path = urlparse(text).path
        m = re.search(r"/in/([^/?#]+)", path)
        if not m:
            return ""
        text = m.group(1)
    return unquote(text).strip("/").lower()


def _split_first_last(full_name: str) -> tuple[str, str]:
    parts = full_name.strip().split()
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return " ".join(parts[:-1]), parts[-1]


def _epoch_ms_to_date(value: Any) -> str:
    if isinstance(value, (int, float)) and value > 100_000_000_000:
        try:
            dt = datetime.fromtimestamp(value / 1000.0, tz=timezone.utc)
            return dt.strftime("%Y-%m-%d")
        except (OSError, ValueError, OverflowError):
            return ""
    return ""


def is_connections_api_url(url: str) -> bool:
    """Return True if a Voyager URL looks like a 1st-degree connections response."""
    low = url.lower()
    if "linkedin.com/voyager/api/" not in low:
        return False
    if any(bad in low for bad in ("pymk", "recommended", "invitation", "peopleyoumayknow")):
        return False
    return "connection" in low


def _extract_profile_fields(obj: dict[str, Any]) -> LinkedInConnection | None:
    slug = normalize_profile_slug(str(obj.get("publicIdentifier") or ""))
    if not slug:
        # Sometimes only navigationUrl or profileUrl is present
        for k in ("navigationUrl", "profileUrl", "url"):
            if obj.get(k):
                slug = normalize_profile_slug(str(obj[k]))
                if slug:
                    break
    if not slug:
        return None

    first = str(obj.get("firstName") or "").strip()
    last = str(obj.get("lastName") or "").strip()
    full_name = f"{first} {last}".strip()
    if not full_name:
        # GraphQL sometimes nests localized text or uses `title.text`
        title_obj = obj.get("title")
        if isinstance(title_obj, dict) and title_obj.get("text"):
            full_name = str(title_obj["text"]).strip()
            first, last = _split_first_last(full_name)
    if not full_name:
        return None

    headline = str(obj.get("headline") or obj.get("occupation") or "").strip()
    if not headline:
        sub = obj.get("primarySubtitle") or obj.get("subtitle")
        if isinstance(sub, dict) and sub.get("text"):
            headline = str(sub["text"]).strip()

    company = extract_company_from_headline(headline)
    return LinkedInConnection(
        slug=slug,
        full_name=full_name,
        first_name=first,
        last_name=last,
        profile_url=f"https://www.linkedin.com/in/{slug}",
        headline=headline,
        company=company,
        from_network=True,
    )


def parse_voyager_connections_payload(payload: Any) -> list[LinkedInConnection]:
    """Extract 1st-degree connections from LinkedIn's Voyager JSON payloads.

    Supports normalized JSON (`included` array with Connection + Profile URNs) as well as
    inline `elements` responses without hardcoding any GraphQL queryId.
    """
    if not isinstance(payload, dict):
        return []

    included = payload.get("included")
    profiles_by_urn: dict[str, LinkedInConnection] = {}
    connection_items: list[dict[str, Any]] = []

    if isinstance(included, list):
        for item in included:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("$type") or "")
            urn = str(item.get("entityUrn") or item.get("objectUrn") or "")

            if "connection" in item_type.lower() and (
                "connectedMember" in item
                or "*connectedMember" in item
                or "connectedMemberResolutionResult" in item
            ):
                connection_items.append(item)
                continue

            prof = _extract_profile_fields(item)
            if prof is not None and urn:
                profiles_by_urn[urn] = prof

    results: dict[str, LinkedInConnection] = {}

    # 1. Preferred path: resolve Connection entities -> their connectedMember Profile URN
    for conn_item in connection_items:
        created = _epoch_ms_to_date(conn_item.get("createdAt"))
        resolved: LinkedInConnection | None = None

        inline_member = conn_item.get("connectedMemberResolutionResult")
        if isinstance(inline_member, dict):
            resolved = _extract_profile_fields(inline_member)

        if resolved is None:
            for key in ("*connectedMember", "connectedMember"):
                ref = conn_item.get(key)
                if isinstance(ref, str) and ref in profiles_by_urn:
                    base = profiles_by_urn[ref]
                    resolved = LinkedInConnection(**base.__dict__)
                    break
                if isinstance(ref, dict):
                    resolved = _extract_profile_fields(ref)
                    if resolved:
                        break

        if resolved is not None:
            if created and not resolved.connected_on:
                resolved.connected_on = created
            results[resolved.slug] = resolved

    if results:
        return list(results.values())

    # 2. Recursive fallback for inline `elements` / `connectedMemberResolutionResult` structures
    def _walk(node: Any) -> None:
        if isinstance(node, list):
            for el in node:
                _walk(el)
        elif isinstance(node, dict):
            if "connectedMemberResolutionResult" in node and isinstance(
                node["connectedMemberResolutionResult"], dict
            ):
                prof = _extract_profile_fields(node["connectedMemberResolutionResult"])
                if prof:
                    created = _epoch_ms_to_date(node.get("createdAt"))
                    if created:
                        prof.connected_on = created
                    results[prof.slug] = prof
                    return
            for v in node.values():
                if isinstance(v, (dict, list)):
                    _walk(v)

    _walk(payload.get("data"))
    _walk(payload.get("elements"))
    if results:
        return list(results.values())

    # 3. Last-resort fallback: Profile/MiniProfile entries in `included` (for connections endpoints)
    for prof in profiles_by_urn.values():
        results[prof.slug] = prof
    return list(results.values())


def merge_connections(
    existing: dict[str, LinkedInConnection],
    incoming: list[LinkedInConnection],
) -> int:
    """Merge incoming connections into `existing` (keyed by slug); return count of new slugs."""
    added = 0
    for item in incoming:
        if not item.slug or not item.full_name:
            continue
        cur = existing.get(item.slug)
        if cur is None:
            if not item.company and item.headline:
                item.company = extract_company_from_headline(item.headline)
            if not item.first_name and not item.last_name:
                item.first_name, item.last_name = _split_first_last(item.full_name)
            if not item.profile_url:
                item.profile_url = f"https://www.linkedin.com/in/{item.slug}"
            existing[item.slug] = item
            added += 1
            continue

        # Prefer structured Voyager network fields over noisier DOM text, filling any gaps
        if item.from_network and not cur.from_network:
            cur.full_name = item.full_name or cur.full_name
            cur.first_name = item.first_name or cur.first_name
            cur.last_name = item.last_name or cur.last_name
            if item.headline:
                cur.headline = item.headline
                cur.company = extract_company_from_headline(item.headline) or cur.company
            if item.connected_on:
                cur.connected_on = item.connected_on
            cur.from_network = True
        else:
            if not cur.headline and item.headline:
                cur.headline = item.headline
                cur.company = extract_company_from_headline(item.headline) or cur.company
            if not cur.company and item.company:
                cur.company = item.company
            if not cur.connected_on and item.connected_on:
                cur.connected_on = item.connected_on
    return added


def write_linkedin_connections_csv(
    connections: list[LinkedInConnection],
    output_path: str | Path,
) -> Path:
    """Write extracted connections in standard LinkedIn Connections.csv column layout."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "First Name",
        "Last Name",
        "URL",
        "Email Address",
        "Company",
        "Position",
        "Connected On",
    ]
    sorted_conns = sorted(connections, key=lambda c: c.full_name.lower())
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for c in sorted_conns:
            first, last = (c.first_name, c.last_name)
            if not first and not last:
                first, last = _split_first_last(c.full_name)
            company = c.company or extract_company_from_headline(c.headline)
            writer.writerow(
                {
                    "First Name": first,
                    "Last Name": last,
                    "URL": c.profile_url or f"https://www.linkedin.com/in/{c.slug}",
                    "Email Address": "",
                    "Company": company,
                    "Position": c.headline,
                    "Connected On": c.connected_on,
                }
            )
    return path


def find_system_browser(preferred: str = "auto") -> str:
    """Locate a local Chromium-based browser (Chrome / Edge / Brave / Arc / Chromium)."""
    pref = preferred.strip().lower()
    if pref not in ("auto", "edge", "chrome", "brave", "arc", "chromium"):
        if Path(preferred).exists():
            return preferred
        found = shutil.which(preferred)
        if found:
            return found
        raise FileNotFoundError(f"Browser executable not found: {preferred}")

    candidates: list[str] = []
    if sys.platform == "win32":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        local = os.environ.get("LocalAppData", "")
        by_name: dict[str, list[str]] = {
            "edge": [
                os.path.join(pf86, r"Microsoft\Edge\Application\msedge.exe"),
                os.path.join(pf, r"Microsoft\Edge\Application\msedge.exe"),
            ],
            "chrome": [
                os.path.join(pf, r"Google\Chrome\Application\chrome.exe"),
                os.path.join(pf86, r"Google\Chrome\Application\chrome.exe"),
                os.path.join(local, r"Google\Chrome\Application\chrome.exe"),
            ],
            "brave": [
                os.path.join(pf, r"BraveSoftware\Brave-Browser\Application\brave.exe"),
                os.path.join(local, r"BraveSoftware\Brave-Browser\Application\brave.exe"),
            ],
            "chromium": [
                os.path.join(local, r"Chromium\Application\chrome.exe"),
            ],
        }
        order = ["edge", "chrome", "brave", "chromium"]
        if pref in by_name:
            order = [pref] + [k for k in order if k != pref]
        for key in order:
            candidates.extend(by_name.get(key, []))
    elif sys.platform == "darwin":
        home_apps = os.path.expanduser("~/Applications")
        app_specs: dict[str, str] = {
            "chrome": "Google Chrome.app/Contents/MacOS/Google Chrome",
            "edge": "Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "brave": "Brave Browser.app/Contents/MacOS/Brave Browser",
            "arc": "Arc.app/Contents/MacOS/Arc",
            "chromium": "Chromium.app/Contents/MacOS/Chromium",
            "vivaldi": "Vivaldi.app/Contents/MacOS/Vivaldi",
        }
        order = ["chrome", "edge", "brave", "arc", "chromium", "vivaldi"]
        if pref in app_specs:
            order = [pref] + [k for k in order if k != pref]
        for key in order:
            rel = app_specs[key]
            candidates.append(f"/Applications/{rel}")
            candidates.append(os.path.join(home_apps, rel))
        for hb in ("/opt/homebrew/bin/chromium", "/usr/local/bin/chromium"):
            candidates.append(hb)
    else:
        linux_bins: dict[str, list[str]] = {
            "chrome": ["google-chrome", "google-chrome-stable"],
            "chromium": ["chromium", "chromium-browser"],
            "edge": ["microsoft-edge", "microsoft-edge-stable"],
            "brave": ["brave-browser", "brave-browser-stable"],
        }
        order = ["chrome", "chromium", "edge", "brave"]
        if pref in linux_bins:
            order = [pref] + [k for k in order if k != pref]
        for key in order:
            for b in linux_bins.get(key, []):
                w = shutil.which(b)
                if w:
                    candidates.append(w)

    for c in candidates:
        if c and Path(c).exists():
            return c

    raise FileNotFoundError(
        "Could not find Chrome, Edge, Brave, Arc, or Chromium. "
        "Pass --browser <path-to-browser-executable>."
    )


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _discover_cdp_ws_url(
    cdp_http_url: str,
    timeout_s: float = 20.0,
    proc: subprocess.Popen[bytes] | None = None,
    profile_dir: Path | None = None,
) -> str:
    base = cdp_http_url.rstrip("/")
    deadline = time.time() + timeout_s
    last_err = ""
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            hint = (
                f" Another browser window is likely already using profile '{profile_dir}'. "
                f"Close it and retry (or pass --profile-dir / --browser chrome)."
                if profile_dir
                else ""
            )
            raise RuntimeError(
                f"Browser exited immediately (code {proc.returncode}) "
                f"before CDP became ready.{hint}"
            )
        try:
            r = httpx.get(f"{base}/json/list", timeout=1.5, trust_env=False)
            r.raise_for_status()
            targets = r.json()
            pages = [
                t
                for t in targets
                if t.get("type") == "page" and t.get("webSocketDebuggerUrl")
            ]
            for t in pages:
                if "linkedin.com" in str(t.get("url") or "").lower():
                    return str(t["webSocketDebuggerUrl"])
            if pages:
                return str(pages[0]["webSocketDebuggerUrl"])
        except Exception as exc:
            last_err = str(exc)
        time.sleep(0.25)
    raise TimeoutError(f"Browser CDP endpoint did not become ready at {base}: {last_err}")


_DOM_EXTRACT_JS = r"""
(() => {
  const main = document.querySelector('main#workspace')
    || document.querySelector('main')
    || document.body;
  const headerText = (main.innerText || '').slice(0, 800);
  let expectedTotal = null;
  const mEn = headerText.match(/(\d[\d,]*)\s+connections?\b/i);
  const mZh = headerText.match(/(\d[\d,]*)\s*位好友/);
  const mHit = mEn || mZh;
  if (mHit) {
    expectedTotal = parseInt(mHit[1].replace(/,/g, ''), 10);
  }

  function findCardContainer(link) {
    const classicSel = 'li, [data-view-name="connections-list-item"], .mn-connection-card';
    const classic = link.closest(classicSel);
    if (classic) return classic;

    // LinkedIn 2026 SDUI: each connection card is a direct child inside [data-testid="lazy-column"]
    const lazyCol = link.closest('[data-testid="lazy-column"]');
    if (lazyCol) {
      let cur = link;
      while (cur && cur.parentElement && cur.parentElement !== lazyCol) {
        cur = cur.parentElement;
      }
      if (cur && cur.parentElement === lazyCol) return cur;
    }

    // Fallback: walk up until ancestor contains Message / More actions without engulfing whole main
    let cur = link.parentElement;
    for (let depth = 0; depth < 6 && cur && cur !== main && cur !== document.body; depth++) {
      const linkCount = cur.querySelectorAll('a[href*="/in/"]').length;
      if (linkCount <= 3 && cur.querySelector('button')) {
        return cur;
      }
      cur = cur.parentElement;
    }
    return link.parentElement?.parentElement || link.parentElement;
  }

  const bySlug = new Map();
  const links = Array.from(main.querySelectorAll('a[href*="/in/"]'));
  for (const a of links) {
    if (a.closest('aside, nav, header, footer, [role="dialog"]')) continue;
    const href = a.getAttribute('href') || '';
    const m = href.match(/\/in\/([^/?#]+)/);
    if (!m) continue;
    const slug = decodeURIComponent(m[1]).toLowerCase();
    if (!slug) continue;

    const card = findCardContainer(a);
    if (!card) continue;

    const noiseRe = new RegExp(
      '^(Message|发消息|Remove connection|移除好友|Member.?s name|Open actions|More actions.*)$',
      'i'
    );
    const rawLines = (card.innerText || '')
      .split('\n')
      .map(s => s.trim())
      .filter(Boolean)
      .filter(s => !noiseRe.test(s));

    // Name: prefer classic name element, or "More actions for <Name>" aria-label, or text link
    let name = '';
    const nameEl = card.querySelector(
      '.mn-connection-card__name, [class*="connection-card__name"]'
    );
    if (nameEl && nameEl.innerText.trim()) {
      name = nameEl.innerText.trim();
    }
    if (!name) {
      const moreBtn = card.querySelector('button[aria-label^="More actions for "]');
      if (moreBtn) {
        const lbl = moreBtn.getAttribute('aria-label') || '';
        name = lbl.replace(/^More actions for\s+/i, '').trim();
      }
    }
    if (!name) {
      const linkText = (a.innerText || '').split('\n')[0].trim();
      if (linkText && !/^Member.?s/i.test(linkText)) {
        name = linkText;
      } else if (rawLines.length > 0) {
        name = rawLines[0];
      }
    }
    if (!name) continue;

    let headline = '';
    const occEl = card.querySelector(
      '.mn-connection-card__occupation, [class*="connection-card__occupation"]'
    );
    if (occEl && occEl.innerText.trim()) {
      headline = occEl.innerText.trim();
    } else {
      for (const ln of rawLines) {
        if (ln === name) continue;
        if (/^(Connected|成为好友|建立联系)/i.test(ln)) continue;
        headline = ln;
        break;
      }
    }

    let connectedOn = '';
    const timeEl = card.querySelector('time, [class*="time-badge"]');
    if (timeEl && timeEl.innerText.trim()) {
      connectedOn = timeEl.innerText.trim();
    } else {
      const dateLine = rawLines.find(ln => /^(Connected|成为好友|建立联系)/i.test(ln));
      if (dateLine) connectedOn = dateLine;
    }

    const existing = bySlug.get(slug);
    if (!existing) {
      bySlug.set(slug, {
        slug,
        name,
        headline,
        connected_on: connectedOn,
        url: `https://www.linkedin.com/in/${slug}`,
      });
    } else {
      if (!existing.headline && headline) existing.headline = headline;
      if (!existing.connected_on && connectedOn) existing.connected_on = connectedOn;
    }
  }

  const scrollHeight = Math.max(
    main.scrollHeight || 0,
    document.documentElement.scrollHeight || 0,
    document.body ? document.body.scrollHeight : 0
  );

  // Check whether a "Load more" / "Show more" button is currently present
  const moreRe = /^(load more|show more|show more results|see more|显示更多|加载更多)$/i;
  let hasMoreBtn = false;
  for (const btn of Array.from(main.querySelectorAll('button'))) {
    const txt = (btn.innerText || '').replace(/\s+/g, ' ').trim();
    if (moreRe.test(txt) && btn.offsetParent !== null) {
      hasMoreBtn = true;
      break;
    }
  }

  return {
    href: location.href,
    expected_total: expectedTotal,
    scroll_height: scrollHeight,
    has_more_btn: hasMoreBtn,
    items: Array.from(bySlug.values()),
  };
})()
"""

_SCROLL_STEP_JS = r"""
(() => {
  const main = document.querySelector('main#workspace')
    || document.querySelector('main')
    || document.scrollingElement
    || document.body;

  // 1. Scroll the real scrollable container(s) down toward the bottom
  const targets = [main];
  if (main && main !== document.documentElement) {
    for (const el of Array.from(main.querySelectorAll('div, section, ul'))) {
      if (el.scrollHeight > el.clientHeight + 80 && el.clientHeight > 150) {
        const oy = getComputedStyle(el).overflowY;
        if (oy === 'auto' || oy === 'scroll') targets.push(el);
      }
    }
  }
  for (const el of targets) {
    if (!el) continue;
    el.scrollTop = el.scrollHeight;
    el.dispatchEvent(new Event('scroll', { bubbles: true }));
  }
  window.scrollTo(0, document.documentElement.scrollHeight || document.body.scrollHeight);

  // 2. Click "Load more" / "Show more results" button if visible and enabled
  const moreRe = /^(load more|show more|show more results|see more|显示更多|加载更多)$/i;
  let clickedMore = false;
  const scope = main || document;
  for (const btn of Array.from(scope.querySelectorAll('button'))) {
    const txt = (btn.innerText || '').replace(/\s+/g, ' ').trim();
    if (moreRe.test(txt) && !btn.disabled && btn.offsetParent !== null) {
      btn.scrollIntoView({ behavior: 'instant', block: 'center' });
      btn.click();
      clickedMore = true;
      break;
    }
  }

  return { clicked_more: clickedMore };
})()
"""


class _CdpSession:
    """Minimal async CDP client with background Network event listener."""

    def __init__(self, ws: Any) -> None:
        self._ws = ws
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._tracked_requests: dict[str, str] = {}
        self._body_tasks: set[asyncio.Task[None]] = set()
        self.on_connections: Callable[[list[LinkedInConnection]], None] | None = None
        self.network_responses_parsed = 0
        self._reader_task = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        try:
            async for raw in self._ws:
                msg = json.loads(raw)
                if "id" in msg:
                    fut = self._pending.pop(msg["id"], None)
                    if fut and not fut.done():
                        if "error" in msg:
                            fut.set_exception(RuntimeError(str(msg["error"])))
                        else:
                            fut.set_result(msg.get("result", {}))
                elif "method" in msg:
                    self._handle_event(msg["method"], msg.get("params") or {})
        except Exception:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(RuntimeError("CDP connection closed"))
            self._pending.clear()

    def _handle_event(self, method: str, params: dict[str, Any]) -> None:
        if method == "Network.responseReceived":
            req_id = str(params.get("requestId") or "")
            resp = params.get("response") or {}
            url = str(resp.get("url") or "")
            status = int(resp.get("status") or 0)
            if req_id and status == 200 and is_connections_api_url(url):
                self._tracked_requests[req_id] = url
        elif method == "Network.loadingFinished":
            req_id = str(params.get("requestId") or "")
            if req_id in self._tracked_requests:
                self._tracked_requests.pop(req_id, None)
                task = asyncio.create_task(self._fetch_and_parse_body(req_id))
                self._body_tasks.add(task)
                task.add_done_callback(self._body_tasks.discard)

    async def _fetch_and_parse_body(self, req_id: str) -> None:
        try:
            res = await self.call("Network.getResponseBody", {"requestId": req_id})
            body = res.get("body") or ""
            if res.get("base64Encoded"):
                body = base64.b64decode(body).decode("utf-8", errors="replace")
            if not body:
                return
            payload = json.loads(body)
            conns = parse_voyager_connections_payload(payload)
            if conns:
                self.network_responses_parsed += 1
                if self.on_connections:
                    self.on_connections(conns)
        except Exception:
            # Non-JSON or evicted body — DOM fallback covers it seamlessly
            return

    async def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        self._next_id += 1
        req_id = self._next_id
        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[req_id] = fut
        await self._ws.send(json.dumps({"id": req_id, "method": method, "params": params or {}}))
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as exc:
            self._pending.pop(req_id, None)
            raise TimeoutError(
                f"CDP call '{method}' timed out after {timeout:.0f}s."
            ) from exc

    async def eval_js(self, expression: str) -> Any:
        res = await self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
        )
        return (res.get("result") or {}).get("value")

    async def close(self) -> None:
        if self._body_tasks:
            await asyncio.gather(*list(self._body_tasks), return_exceptions=True)
        self._reader_task.cancel()
        try:
            await self._reader_task
        except asyncio.CancelledError:
            pass


def _is_login_or_checkpoint_url(url: str) -> bool:
    low = url.lower()
    return any(
        tok in low
        for tok in ("/login", "/uas/login", "/checkpoint", "/authwall", "/signup", "about:blank")
    )


async def _fetch_connections_async(
    ws_url: str,
    *,
    max_connections: int = 0,
    scroll_delay: float = 1.6,
    login_timeout_s: float = 300.0,
    on_status: Callable[[str], None] | None = None,
    on_progress: Callable[[int, int | None], None] | None = None,
    close_browser_when_done: bool = False,
) -> list[LinkedInConnection]:
    connections: dict[str, LinkedInConnection] = {}

    async with websockets.connect(ws_url, max_size=64 * 1024 * 1024) as ws:
        cdp = _CdpSession(ws)
        cdp.on_connections = lambda items: merge_connections(connections, items)

        try:
            await cdp.call("Page.enable")
            await cdp.call("Network.enable")

            if on_status:
                on_status("Opening LinkedIn Connections page...")
            await cdp.call("Page.navigate", {"url": LINKEDIN_CONNECTIONS_URL}, timeout=60.0)
            await asyncio.sleep(3.5)

            # Wait for user to sign in if redirected to login / checkpoint / 2FA
            login_prompted = False
            deadline = time.time() + login_timeout_s
            while time.time() < deadline:
                href = str(await cdp.eval_js("location.href") or "")
                if not _is_login_or_checkpoint_url(href):
                    if "/mynetwork/invite-connect/connections" not in href.lower():
                        await cdp.call(
                            "Page.navigate", {"url": LINKEDIN_CONNECTIONS_URL}, timeout=60.0
                        )
                        await asyncio.sleep(3.5)
                        href = str(await cdp.eval_js("location.href") or "")
                    if "/mynetwork/invite-connect/connections" in href.lower():
                        break
                if not login_prompted and on_status:
                    on_status(
                        "Please sign in to LinkedIn in the browser window "
                        "(waiting up to 5 minutes; session will be saved locally for next time)..."
                    )
                    login_prompted = True
                await asyncio.sleep(1.5)
            else:
                raise TimeoutError("Timed out waiting for LinkedIn login to complete.")

            if on_status:
                on_status("Logged in! Scrolling connections list at human pace...")

            expected_total: int | None = None
            stale_rounds = 0
            last_height = 0
            last_count = 0

            # Give initial network/DOM batch a moment to settle
            await asyncio.sleep(2.5)

            while True:
                dom = await cdp.eval_js(_DOM_EXTRACT_JS)
                has_more_btn = False
                if isinstance(dom, dict):
                    if dom.get("expected_total"):
                        expected_total = int(dom["expected_total"])
                    has_more_btn = bool(dom.get("has_more_btn"))
                    dom_items: list[LinkedInConnection] = []
                    for row in dom.get("items") or []:
                        slug = normalize_profile_slug(str(row.get("slug") or ""))
                        name = str(row.get("name") or "").strip()
                        if not slug or not name:
                            continue
                        first, last = _split_first_last(name)
                        hl = str(row.get("headline") or "").strip()
                        dom_items.append(
                            LinkedInConnection(
                                slug=slug,
                                full_name=name,
                                first_name=first,
                                last_name=last,
                                profile_url=f"https://www.linkedin.com/in/{slug}",
                                headline=hl,
                                company=extract_company_from_headline(hl),
                                connected_on=str(row.get("connected_on") or "").strip(),
                                from_network=False,
                            )
                        )
                    merge_connections(connections, dom_items)
                    cur_height = int(dom.get("scroll_height") or 0)
                else:
                    cur_height = last_height

                cur_count = len(connections)
                if on_progress:
                    on_progress(cur_count, expected_total)

                if max_connections > 0 and cur_count >= max_connections:
                    break
                if expected_total and cur_count >= expected_total:
                    break

                if cur_count == last_count and cur_height == last_height:
                    stale_rounds += 1
                    limit_rounds = 8 if has_more_btn else 5
                    if stale_rounds >= limit_rounds:
                        break
                else:
                    stale_rounds = 0
                    last_count = cur_count
                    last_height = cur_height

                step_res = await cdp.eval_js(_SCROLL_STEP_JS)
                clicked_more = isinstance(step_res, dict) and bool(step_res.get("clicked_more"))
                jitter = random.uniform(0.8, 1.3)
                base_wait = max(0.8, scroll_delay * jitter)

                if clicked_more:
                    # Wait for the next batch to actually arrive (handles slow Wi-Fi gracefully)
                    await asyncio.sleep(base_wait)
                    wait_deadline = time.time() + 10.0
                    while time.time() < wait_deadline:
                        probe = await cdp.eval_js(
                            "(() => { const m = document.querySelector('main#workspace')"
                            " || document.querySelector('main') || document.body;"
                            " return { h: m.scrollHeight || 0,"
                            " n: m.querySelectorAll('a[href*=\"/in/\"]').length }; })()"
                        )
                        if isinstance(probe, dict) and int(probe.get("h") or 0) > cur_height + 50:
                            break
                        await asyncio.sleep(0.5)
                else:
                    await asyncio.sleep(base_wait + (0.8 if stale_rounds >= 2 else 0.0))

            if close_browser_when_done:
                try:
                    await cdp.call("Browser.close")
                except Exception:
                    pass
        finally:
            await cdp.close()

    result = list(connections.values())
    if max_connections > 0:
        result = result[:max_connections]
    return result


def fetch_linkedin_connections_via_browser(
    *,
    profile_dir: str | Path = ".cache/linkedin-browser-profile",
    browser: str = "auto",
    cdp_url: str | None = None,
    max_connections: int = 0,
    scroll_delay: float = 1.6,
    login_timeout_s: float = 300.0,
    on_status: Callable[[str], None] | None = None,
    on_progress: Callable[[int, int | None], None] | None = None,
) -> list[LinkedInConnection]:
    """Launch a normal system Chrome/Edge window (or attach via --cdp-url) and collect
    1st-degree LinkedIn connections passively via CDP Network + DOM extraction.
    """
    proc: subprocess.Popen[bytes] | None = None
    spawned = False

    if cdp_url:
        ws_url = _discover_cdp_ws_url(cdp_url)
    else:
        browser_exe = find_system_browser(browser)
        prof_path = Path(profile_dir).resolve()
        prof_path.mkdir(parents=True, exist_ok=True)
        port = _pick_free_port()
        if on_status:
            on_status(f"Launching {Path(browser_exe).name} (persistent profile: {prof_path})")
        proc = subprocess.Popen(
            [
                browser_exe,
                f"--remote-debugging-port={port}",
                f"--user-data-dir={prof_path}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-mode",
                "--disable-session-crashed-bubble",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        spawned = True
        ws_url = _discover_cdp_ws_url(
            f"http://127.0.0.1:{port}",
            timeout_s=25.0,
            proc=proc,
            profile_dir=prof_path,
        )

    try:
        return asyncio.run(
            _fetch_connections_async(
                ws_url,
                max_connections=max_connections,
                scroll_delay=scroll_delay,
                login_timeout_s=login_timeout_s,
                on_status=on_status,
                on_progress=on_progress,
                close_browser_when_done=spawned,
            )
        )
    finally:
        if proc is not None:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
