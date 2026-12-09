from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from ..models import DirectoryAttendee
from ..normalize import normalize_name
from .http import build_http_client, request_with_retry

DEFAULT_ALGOLIA_APP_ID = "DF83EJF5BO"
DEFAULT_ATTENDEES_INDEX = "attendees-prod"
NEURIPS_BASE_URL = "https://neurips.cc"


def _load_dotenv_file(dotenv_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not dotenv_path.exists():
        return values
    for raw_line in dotenv_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            values[key] = val
    return values


@dataclass
class AlgoliaConfig:
    app_id: str = ""
    attendees_key: str = ""
    attendees_index: str = DEFAULT_ATTENDEES_INDEX
    drf_token: str = ""
    conference_id: str = ""
    min_interval: float = 0.2

    @property
    def configured(self) -> bool:
        return bool(self.app_id and self.attendees_key)


def load_algolia_config(
    bundle_file: str | Path | None = None,
    *,
    dotenv_path: str | Path | None = ".env",
    min_interval: float | None = None,
) -> AlgoliaConfig:
    """Load NeurIPS App Algolia credentials from bundle.json, .env, or env vars."""
    dotenv_vals = _load_dotenv_file(Path(dotenv_path)) if dotenv_path else {}

    def get_var(name: str, default: str = "") -> str:
        val = os.environ.get(name)
        if val is not None and val.strip():
            return val.strip()
        return dotenv_vals.get(name, default).strip()

    resolved_bundle: Path | None = None
    if bundle_file:
        resolved_bundle = Path(bundle_file)
    else:
        env_bundle = get_var("NEURIPS_BUNDLE_FILE")
        if env_bundle:
            resolved_bundle = Path(env_bundle)
        elif Path("bundle.json").exists():
            resolved_bundle = Path("bundle.json")

    bundle: dict[str, Any] = {}
    if resolved_bundle is not None:
        if not resolved_bundle.exists():
            raise FileNotFoundError(f"Token bundle file not found: {resolved_bundle}")
        bundle = json.loads(resolved_bundle.read_text(encoding="utf-8-sig"))

    algolia = bundle.get("algolia") if isinstance(bundle.get("algolia"), dict) else {}

    app_id = (
        get_var("NEURIPS_ALGOLIA_APP_ID")
        or str(algolia.get("app_id") or "")
        or (DEFAULT_ALGOLIA_APP_ID if get_var("NEURIPS_ALGOLIA_ATTENDEES_KEY") else "")
    )
    attendees_key = get_var("NEURIPS_ALGOLIA_ATTENDEES_KEY") or str(
        algolia.get("attendees_search_key") or ""
    )
    attendees_index = (
        get_var("NEURIPS_ALGOLIA_ATTENDEES_INDEX")
        or str(algolia.get("attendees_index") or "")
        or DEFAULT_ATTENDEES_INDEX
    )
    drf_token = get_var("NEURIPS_DRF_TOKEN") or str(bundle.get("auth_token") or "")
    conference_id = str(bundle.get("conference_id") or "")

    interval = (
        min_interval
        if min_interval is not None
        else float(get_var("NEURIPS_MIN_REQUEST_INTERVAL", "0.2") or "0.2")
    )

    return AlgoliaConfig(
        app_id=app_id,
        attendees_key=attendees_key,
        attendees_index=attendees_index,
        drf_token=drf_token,
        conference_id=conference_id,
        min_interval=interval,
    )


def _normalize_location_id(raw: Any) -> str:
    val = str(raw or "").strip().lower()
    if not val:
        return ""
    return val.capitalize()


def _hit_to_attendee(hit: dict[str, Any]) -> DirectoryAttendee:
    return DirectoryAttendee(
        id=str(hit.get("objectID") or hit.get("user_id") or ""),
        full_name=str(hit.get("full_name") or hit.get("badge_name") or "").strip(),
        affiliation=str(hit.get("institution") or "").strip(),
        affiliation_type=str(hit.get("affiliation_type") or "").strip(),
        country=str(hit.get("country") or "").strip(),
        location=_normalize_location_id(hit.get("location_id") or hit.get("location")),
        pronoun=str(hit.get("pronoun") or "").strip(),
        user_id=hit.get("user_id"),
        authorships=hit.get("authorships"),
        visible=bool(hit.get("visible", True)),
    )


class AlgoliaDirectoryClient:
    """Read-only, rate-limited, cached client for the NeurIPS App Algolia attendee index.

    The search key issued by neurips.cc is server-side restricted to `visible:true`,
    so only attendees who opted in to visibility in the NeurIPS app can be returned.
    """

    def __init__(
        self,
        config: AlgoliaConfig,
        *,
        cache_path: str | Path | None = None,
        client: httpx.Client | None = None,
        proxy: str | None = None,
    ) -> None:
        if not config.configured:
            raise ValueError(
                "Algolia attendee directory credentials are missing. "
                "Supply --bundle bundle.json or set NEURIPS_ALGOLIA_ATTENDEES_KEY."
            )
        self._cfg = config
        self._proxy = proxy
        self._owns_client = client is None
        self._client = client or build_http_client(timeout=20.0, proxy=proxy)
        self._last_request = 0.0
        self._cache_path = Path(cache_path) if cache_path else None
        self._query_cache: dict[str, list[dict[str, Any]]] = {}
        self._cache_dirty = False
        self.live_requests = 0
        self.cache_hits = 0

        if self._cache_path and self._cache_path.exists():
            try:
                loaded = json.loads(self._cache_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._query_cache = loaded
            except Exception:
                self._query_cache = {}

    def close(self) -> None:
        self.save_cache()
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> AlgoliaDirectoryClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def save_cache(self) -> None:
        if not self._cache_path or not self._cache_dirty:
            return
        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._query_cache, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._cache_path)
        self._cache_dirty = False

    def _throttle(self) -> None:
        wait = self._cfg.min_interval - (time.time() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.time()

    def _urls_for_path(self, path: str) -> list[str]:
        hosts = [
            f"{self._cfg.app_id}-dsn.algolia.net",
            f"{self._cfg.app_id}-1.algolianet.com",
            f"{self._cfg.app_id}-2.algolianet.com",
            f"{self._cfg.app_id}-3.algolianet.com",
        ]
        return [f"https://{h}{path}" for h in hosts]

    def _headers(self) -> dict[str, str]:
        return {
            "X-Algolia-API-Key": self._cfg.attendees_key,
            "X-Algolia-Application-Id": self._cfg.app_id,
            "Content-Type": "application/json",
        }

    def _post_with_failover(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        self._throttle()
        self.live_requests += 1
        urls = self._urls_for_path(path)
        last_err: Exception | None = None

        for idx, url in enumerate(urls):
            try:
                resp = request_with_retry(
                    self._client,
                    "POST",
                    url,
                    attempts=2 if idx == 0 else 1,
                    backoff=0.8,
                    proxy=self._proxy,
                    headers=self._headers(),
                    json=body,
                )
            except ConnectionError as exc:
                last_err = exc
                continue

            if resp.status_code == 403:
                raise PermissionError(
                    "Algolia rejected the attendees search key (403: expired or scoped out). "
                    "Re-capture your token bundle from the NeurIPS app."
                )
            if resp.status_code >= 500 and idx + 1 < len(urls):
                last_err = RuntimeError(f"Algolia HTTP {resp.status_code} from {url}")
                continue
            resp.raise_for_status()
            return resp.json()

        assert last_err is not None
        raise last_err

    def _post_query(self, query: str, hits_per_page: int = 20) -> dict[str, Any]:
        return self._post_with_failover(
            f"/1/indexes/{self._cfg.attendees_index}/query",
            {"query": query, "hitsPerPage": hits_per_page, "page": 0},
        )

    @staticmethod
    def _slim_hits(hits: list[Any]) -> list[dict[str, Any]]:
        return [
            {
                "objectID": h.get("objectID"),
                "user_id": h.get("user_id"),
                "full_name": h.get("full_name"),
                "badge_name": h.get("badge_name"),
                "institution": h.get("institution"),
                "affiliation_type": h.get("affiliation_type"),
                "country": h.get("country"),
                "location_id": h.get("location_id"),
                "pronoun": h.get("pronoun"),
                "authorships": h.get("authorships"),
                "visible": h.get("visible", True),
            }
            for h in hits
            if isinstance(h, dict)
        ]

    def total_visible(self) -> int:
        data = self._post_query("", hits_per_page=0)
        return int(data.get("nbHits", 0))

    def prefetch_people(
        self,
        names: list[str],
        *,
        limit: int = 20,
        batch_size: int = 30,
        on_progress: Any = None,
    ) -> None:
        """Batch-query Algolia (/1/indexes/*/queries) for all uncached names and persist cache."""
        unique_keys: list[str] = []
        seen: set[str] = set()
        for raw_name in names:
            k = normalize_name(raw_name)
            if k and k not in seen:
                seen.add(k)
                unique_keys.append(k)

        uncached = [k for k in unique_keys if k not in self._query_cache]
        total_uncached = len(uncached)
        if not uncached:
            if on_progress:
                on_progress(0, 0)
            return

        done = 0
        for start in range(0, total_uncached, max(1, batch_size)):
            chunk = uncached[start : start + batch_size]
            body = {
                "requests": [
                    {
                        "indexName": self._cfg.attendees_index,
                        "query": q,
                        "hitsPerPage": limit,
                        "page": 0,
                    }
                    for q in chunk
                ]
            }
            data = self._post_with_failover("/1/indexes/*/queries", body)
            batch_results = data.get("results") or []
            for q, res in zip(chunk, batch_results, strict=False):
                hits = res.get("hits") if isinstance(res, dict) else []
                self._query_cache[q] = self._slim_hits(hits or [])
            self._cache_dirty = True
            self.save_cache()
            done += len(chunk)
            if on_progress:
                on_progress(done, total_uncached)

    def search_person(self, name: str, limit: int = 20) -> list[DirectoryAttendee]:
        """Look up visible attendees matching a single contact name."""
        norm_key = normalize_name(name)
        if not norm_key:
            return []

        if norm_key in self._query_cache:
            self.cache_hits += 1
            return [_hit_to_attendee(h) for h in self._query_cache[norm_key][:limit]]

        data = self._post_query(norm_key, hits_per_page=limit)
        slim_hits = self._slim_hits(data.get("hits") or [])
        self._query_cache[norm_key] = slim_hits
        self._cache_dirty = True
        return [_hit_to_attendee(h) for h in slim_hits]


def _request_mobile_tokens(
    client: httpx.Client,
    *,
    base_url: str,
    csrf_token: str,
    email: str = "",
    proxy: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """Call POST /api/mobile/request-tokens/ (trailing slash avoids 302 POST->GET)."""
    token_url = f"{base_url.rstrip('/')}/api/mobile/request-tokens/"
    headers = {
        "Accept": "application/json",
        "Referer": f"{base_url.rstrip('/')}/",
        "Origin": base_url.rstrip("/"),
    }
    if csrf_token:
        headers["X-CSRFToken"] = csrf_token

    payloads: list[dict[str, Any]] = [{"email": email}, {}] if email else [{}]
    last_status = 0
    last_snippet = ""

    for body in payloads:
        r_tok = request_with_retry(
            client,
            "POST",
            token_url,
            proxy=proxy,
            json=body,
            headers=headers,
        )
        last_status = r_tok.status_code
        if r_tok.status_code == 200:
            payload = r_tok.json()
            if isinstance(payload, dict) and (payload.get("algolia") or payload.get("auth_token")):
                return payload, "Retrieved NeurIPS mobile token bundle via web session."
            return (
                None,
                f"Endpoint returned 200 without algolia/auth_token fields: {list(payload)}",
            )
        last_snippet = r_tok.text[:300].strip()
        if r_tok.status_code not in (400, 415):
            break

    return (
        None,
        f"Web session established, but POST /api/mobile/request-tokens/ returned "
        f"HTTP {last_status}: {last_snippet}",
    )


def fetch_token_bundle_via_web_login(
    email: str,
    password: str,
    *,
    base_url: str = NEURIPS_BASE_URL,
    proxy: str | None = None,
    client: httpx.Client | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """Sign into neurips.cc and exchange the session for the mobile token bundle.

    Returns (bundle_dict, message). If neurips.cc does not accept web-session auth on
    /api/mobile/request-tokens/, returns (None, diagnostic_message).
    """
    owns = client is None
    if client is None:
        client = build_http_client(
            timeout=30.0,
            proxy=proxy,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (neurips-network-matcher/0.1)"},
        )

    try:
        login_url = f"{base_url.rstrip('/')}/accounts/login"
        r_get = request_with_retry(client, "GET", login_url, proxy=proxy)
        r_get.raise_for_status()

        m = re.search(
            r'name=["\']csrfmiddlewaretoken["\']\s+value=["\']([^"\']+)["\']',
            r_get.text,
        )
        csrf = m.group(1) if m else client.cookies.get("csrftoken", "")
        if not csrf:
            return None, "Could not locate Django CSRF token on /accounts/login."

        r_login = request_with_retry(
            client,
            "POST",
            login_url,
            proxy=proxy,
            data={
                "csrfmiddlewaretoken": csrf,
                "username": email,
                "password": password,
                "this_is_the_login_form": "1",
                "nextp": "/MyStuff",
            },
            headers={"Referer": login_url},
        )
        r_login.raise_for_status()

        if "/accounts/login" in str(r_login.url) and "sessionid" not in client.cookies:
            return None, "Login to neurips.cc did not succeed (invalid email/password or 2FA)."

        csrf_after = client.cookies.get("csrftoken", csrf)
        return _request_mobile_tokens(
            client,
            base_url=base_url,
            csrf_token=csrf_after,
            email=email,
            proxy=proxy,
        )
    finally:
        if owns:
            client.close()


def fetch_token_bundle_via_session_cookie(
    sessionid: str,
    *,
    csrftoken: str = "",
    email: str = "",
    base_url: str = NEURIPS_BASE_URL,
    proxy: str | None = None,
    client: httpx.Client | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """Exchange an existing browser neurips.cc `sessionid` cookie for the mobile token bundle."""
    owns = client is None
    if client is None:
        client = build_http_client(
            timeout=30.0,
            proxy=proxy,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (neurips-network-matcher/0.1)"},
        )

    try:
        host = httpx.URL(base_url).host
        client.cookies.set("sessionid", sessionid.strip(), domain=host)
        if csrftoken.strip():
            client.cookies.set("csrftoken", csrftoken.strip(), domain=host)
        else:
            r_home = request_with_retry(
                client, "GET", f"{base_url.rstrip('/')}/MyStuff", proxy=proxy
            )
            r_home.raise_for_status()
            csrftoken = client.cookies.get("csrftoken", "")
        return _request_mobile_tokens(
            client,
            base_url=base_url,
            csrf_token=csrftoken,
            email=email,
            proxy=proxy,
        )
    finally:
        if owns:
            client.close()
