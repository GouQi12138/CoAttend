import json
from pathlib import Path

import httpx
import pytest

from neurips_network_matcher.matcher import MatchOptions, match_contacts
from neurips_network_matcher.models import Contact
from neurips_network_matcher.sources.http import build_http_client, request_with_retry
from neurips_network_matcher.sources.neurips_directory import (
    AlgoliaConfig,
    AlgoliaDirectoryClient,
    fetch_token_bundle_via_web_login,
    load_algolia_config,
)
from neurips_network_matcher.sources.neurips_papers import NeuripsPapersIndex


def _sample_papers_raw() -> dict:
    return {
        "count": 3,
        "results": [
            {
                "id": 1001,
                "name": "Fast Reasoning Models",
                "eventtype": "Oral",
                "decision": "Accept (oral)",
                "session": "Sydney Oral Session 1",
                "room_name": "Hall A",
                "poster_position": "",
                "virtualsite_url": "/virtual/2026/oral/1001",
                "paper_url": "https://openreview.net/forum?id=abc",
                "authors": [
                    {"id": 11, "fullname": "Yang Liu", "institution": "Microsoft Research"},
                    {"id": 12, "fullname": "Félix Moreau", "institution": "Inria, ENS"},
                ],
            },
            {
                "id": 1002,
                "name": "Graph Kernels at Scale",
                "eventtype": "Poster",
                "decision": "Accept (poster)",
                "session": "Paris Poster Session 2",
                "room_name": "Room 3",
                "poster_position": "#P204",
                "virtualsite_url": "/virtual/2026/poster/1002",
                "authors": [
                    {"id": 22, "fullname": "Yang Liu", "institution": "Stanford University"},
                    {"id": 23, "fullname": "Ada Lovelace", "institution": "University of Oxford"},
                ],
            },
        ],
    }


def _mock_algolia_client(
    hits_by_query: dict[str, list[dict]],
    *,
    cache_path: Path | None = None,
    status_code: int = 200,
) -> AlgoliaDirectoryClient:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Algolia-API-Key"] == "test-key"
        assert request.headers["X-Algolia-Application-Id"] == "DF83EJF5BO"
        body = json.loads(request.content.decode("utf-8"))
        q = body.get("query", "")
        if status_code != 200:
            return httpx.Response(status_code, json={"message": "Forbidden"})
        if body.get("hitsPerPage") == 0:
            return httpx.Response(200, json={"nbHits": 19701, "hits": []})
        return httpx.Response(200, json={"hits": hits_by_query.get(q, [])})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    cfg = AlgoliaConfig(
        app_id="DF83EJF5BO",
        attendees_key="test-key",
        attendees_index="attendees-prod",
        min_interval=0.0,
    )
    return AlgoliaDirectoryClient(cfg, cache_path=cache_path, client=http_client)


def test_papers_index_separates_homonyms_and_filters_locations():
    idx_all = NeuripsPapersIndex.from_raw(_sample_papers_raw())
    assert idx_all.paper_count == 2
    assert len(idx_all.authors) == 4
    yang_cands = idx_all.find_candidates("Yang Liu")
    # Two distinct author_ids must remain separate
    assert len(yang_cands) == 2
    assert {c[0].institutions[0] for c in yang_cands} == {
        "Microsoft Research",
        "Stanford University",
    }

    idx_sydney = NeuripsPapersIndex.from_raw(_sample_papers_raw(), locations={"Sydney"})
    assert idx_sydney.paper_count == 1
    assert len(idx_sydney.find_candidates("Ada Lovelace")) == 0
    assert len(idx_sydney.find_candidates("Yang Liu")) == 1


def test_matcher_disambiguates_homonyms_and_guards_cross_source():
    papers_idx = NeuripsPapersIndex.from_raw(_sample_papers_raw())
    dir_client = _mock_algolia_client(
        {
            "yang liu": [
                {
                    "objectID": "u1",
                    "full_name": "Yang Liu",
                    "institution": "Microsoft",
                    "country": "United States",
                    "visible": True,
                },
                {
                    "objectID": "u2",
                    "full_name": "Yang Liu",
                    "institution": "ETH Zurich",
                    "country": "Switzerland",
                    "visible": True,
                },
            ],
            "non author attendee": [
                {
                    "objectID": "u3",
                    "full_name": "Non Author Attendee",
                    "institution": "Google DeepMind",
                    "country": "United Kingdom",
                    "visible": True,
                }
            ],
        }
    )

    contacts = [
        # Confirmed homonym -> should pick ONLY Microsoft Research author & Microsoft directory hit
        Contact(full_name="Yang Liu", company="MSR"),
        # Unconfirmed homonym -> multiple distinct authors & directory hits share name -> LOW
        Contact(full_name="Yang Liu", company="Unknown Startup"),
        # Non-author attendee found only in App Directory -> HIGH
        Contact(full_name="Non Author Attendee", company="Google"),
        # Accented paper author not in App Directory -> HIGH via paper author
        Contact(full_name="Felix Moreau", company="Inria"),
        # Job switcher (unique paper author, different current company) -> MEDIUM
        Contact(full_name="Ada Lovelace", company="Anthropic"),
        # Non-match
        Contact(full_name="Nobody Here", company="Acme"),
    ]

    matches = match_contacts(contacts, papers_index=papers_idx, directory_client=dir_client)
    assert len(matches) == 5

    by_key = {(m.contact.full_name, m.contact.company): m for m in matches}

    m_msr = by_key[("Yang Liu", "MSR")]
    assert m_msr.confidence == "high"
    assert m_msr.match_sources == ["app_directory", "paper_author"]
    assert m_msr.author_match is not None
    assert [p.paper_id for p in m_msr.author_match.papers] == ["1001"]
    assert m_msr.directory_match is not None and m_msr.directory_match.id == "u1"

    m_ambig = by_key[("Yang Liu", "Unknown Startup")]
    assert m_ambig.confidence == "low"
    assert m_ambig.ambiguous_name is True
    assert "2 NeurIPS profiles share this name" in m_ambig.reason

    m_dir_only = by_key[("Non Author Attendee", "Google")]
    assert m_dir_only.confidence == "high"
    assert m_dir_only.match_sources == ["app_directory"]

    m_paper_only = by_key[("Felix Moreau", "Inria")]
    assert m_paper_only.confidence == "high"
    assert m_paper_only.match_sources == ["paper_author"]
    assert m_paper_only.locations == ["Sydney"]

    m_switched = by_key[("Ada Lovelace", "Anthropic")]
    assert m_switched.confidence == "medium"
    assert m_switched.ambiguous_name is False


def test_algolia_client_caches_queries_and_handles_403(tmp_path: Path):
    cache_file = tmp_path / "algolia.json"
    hits = {"jane doe": [{"objectID": "1", "full_name": "Jane Doe", "institution": "MIT"}]}

    with _mock_algolia_client(hits, cache_path=cache_file) as client1:
        assert client1.total_visible() == 19701
        res1 = client1.search_person("Jane Doe")
        assert len(res1) == 1 and res1[0].affiliation == "MIT"
        assert client1.live_requests == 2  # total_visible + 1 search

    # Second run loads from disk cache with 0 live requests
    with _mock_algolia_client({}, cache_path=cache_file) as client2:
        res2 = client2.search_person("Jane Doe")
        assert len(res2) == 1 and res2[0].full_name == "Jane Doe"
        assert client2.live_requests == 0
        assert client2.cache_hits == 1

    with _mock_algolia_client({}, status_code=403) as bad_client:
        with pytest.raises(PermissionError, match="403"):
            bad_client.search_person("Jane Doe")


def test_algolia_batch_prefetch_and_host_failover(tmp_path: Path):
    seen_hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_hosts.append(request.url.host)
        if request.url.host.endswith("-dsn.algolia.net"):
            raise httpx.ReadTimeout("timed out", request=request)
        assert request.url.path == "/1/indexes/*/queries"
        body = json.loads(request.content.decode("utf-8"))
        out = []
        for req in body["requests"]:
            q = req["query"]
            if q == "alice chen":
                hit = {"objectID": "1", "full_name": "Alice Chen", "institution": "MIT"}
                out.append({"hits": [hit]})
            else:
                out.append({"hits": []})
        return httpx.Response(200, json={"results": out})

    cache_file = tmp_path / "batch_cache.json"
    cfg = AlgoliaConfig(
        app_id="DF83EJF5BO",
        attendees_key="test-key",
        attendees_index="attendees-prod",
        min_interval=0.0,
    )
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    with AlgoliaDirectoryClient(cfg, cache_path=cache_file, client=http_client) as client:
        client.prefetch_people(["Alice Chen", "Bob Nobody", "Alice Chen"], batch_size=10)
        assert client.live_requests == 1
        assert any(h.endswith("-1.algolianet.com") for h in seen_hosts)
        alice = client.search_person("Alice Chen")
        assert len(alice) == 1 and alice[0].affiliation == "MIT"
        assert client.live_requests == 1  # served from cache after prefetch
    assert cache_file.exists()


def test_load_algolia_config_from_bundle_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    for var in (
        "NEURIPS_BUNDLE_FILE",
        "NEURIPS_ALGOLIA_APP_ID",
        "NEURIPS_ALGOLIA_ATTENDEES_KEY",
        "NEURIPS_ALGOLIA_ATTENDEES_INDEX",
        "NEURIPS_DRF_TOKEN",
    ):
        monkeypatch.delenv(var, raising=False)

    bundle = tmp_path / "bundle.json"
    bundle.write_text(
        json.dumps(
            {
                "conference_id": "NeurIPS 2026",
                "auth_token": "drf-abc",
                "algolia": {
                    "app_id": "DF83EJF5BO",
                    "attendees_search_key": "sec-xyz",
                    "attendees_index": "attendees-prod",
                },
            }
        ),
        encoding="utf-8",
    )
    cfg = load_algolia_config(bundle, dotenv_path=None)
    assert cfg.configured is True
    assert cfg.app_id == "DF83EJF5BO"
    assert cfg.attendees_key == "sec-xyz"
    assert cfg.drf_token == "drf-abc"


def test_exclude_low_confidence_option():
    papers_idx = NeuripsPapersIndex.from_raw(_sample_papers_raw())
    contacts = [Contact(full_name="Yang Liu", company="No Match Co")]
    matches = match_contacts(
        contacts,
        papers_index=papers_idx,
        options=MatchOptions(include_low=False),
    )
    assert matches == []


def test_directory_location_filter_and_spacing_name_join():
    papers_idx = NeuripsPapersIndex.from_raw(
        {
            "results": [
                {
                    "id": 9001,
                    "name": "Example Benchmark Paper",
                    "eventtype": "Poster",
                    "session": "Atlanta Poster Session 4",
                    "poster_position": "#A1114",
                    "authors": [
                        {"id": 90001, "fullname": "Wei Jia Chen", "institution": "Example Labs"}
                    ],
                }
            ]
        }
    )
    dir_client = _mock_algolia_client(
        {
            "weijia chen": [
                {
                    "objectID": "u-syd",
                    "full_name": "Weijia Chen",
                    "institution": "Example Labs",
                    "location_id": "sydney",
                    "country": "US",
                    "authorships": ["9001"],
                    "visible": True,
                }
            ],
            "paris person": [
                {
                    "objectID": "u-par",
                    "full_name": "Paris Person",
                    "institution": "Inria",
                    "location_id": "paris",
                    "country": "FR",
                    "visible": True,
                }
            ],
        }
    )

    contacts = [
        Contact(full_name="Weijia Chen", company="Example Labs"),
        Contact(full_name="Paris Person", company="Inria"),
    ]
    # Unfiltered: Weijia Chen matches BOTH App Directory (Sydney) and Paper Author (Atlanta)
    all_matches = match_contacts(contacts, papers_index=papers_idx, directory_client=dir_client)
    by_name = {m.contact.full_name: m for m in all_matches}
    assert by_name["Weijia Chen"].match_sources == ["app_directory", "paper_author"]
    assert by_name["Weijia Chen"].locations == ["Sydney", "Atlanta"]
    assert by_name["Paris Person"].locations == ["Paris"]

    # Location filter "sydney": keeps Sydney attendee, excludes Paris attendee
    syd_matches = match_contacts(
        contacts,
        papers_index=papers_idx,
        directory_client=dir_client,
        options=MatchOptions(locations={"sydney"}),
    )
    assert [m.contact.full_name for m in syd_matches] == ["Weijia Chen"]
    assert syd_matches[0].locations[0] == "Sydney"


def test_build_http_client_honors_env_proxy(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:7890")
    with build_http_client(timeout=5.0) as client:
        assert client._mounts, "Expected env proxy mount to be active"


def test_request_with_retry_recovers_and_formats_dns_error():
    calls = {"n": 0}

    def flaky_handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 2:
            raise httpx.ConnectError("[Errno 11001] getaddrinfo failed", request=request)
        return httpx.Response(200, json={"ok": True})

    with httpx.Client(transport=httpx.MockTransport(flaky_handler)) as c:
        resp = request_with_retry(c, "GET", "https://neurips.cc/test", attempts=2, backoff=0.0)
        assert resp.status_code == 200
        assert calls["n"] == 2

    def always_dns_fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("[Errno 11001] getaddrinfo failed", request=request)

    with httpx.Client(transport=httpx.MockTransport(always_dns_fail)) as c:
        with pytest.raises(ConnectionError, match="DNS lookup failed.*--proxy"):
            request_with_retry(c, "GET", "https://neurips.cc/accounts/login", attempts=1)


def test_fetch_token_bundle_via_web_login_uses_trailing_slash():
    seen_paths: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append((request.method, request.url.path))
        if request.method == "GET" and request.url.path == "/accounts/login":
            return httpx.Response(
                200,
                text='<input name="csrfmiddlewaretoken" value="tok123">',
                headers={"Set-Cookie": "csrftoken=tok123; Path=/"},
            )
        if request.method == "POST" and request.url.path == "/accounts/login":
            return httpx.Response(
                302,
                headers={
                    "Location": "/MyStuff",
                    "Set-Cookie": "sessionid=sess999; Path=/",
                },
            )
        if request.method == "GET" and request.url.path == "/MyStuff":
            return httpx.Response(200, text="MyStuff")
        if request.method == "POST" and request.url.path == "/api/mobile/request-tokens/":
            assert request.headers.get("X-CSRFToken") == "tok123"
            return httpx.Response(
                200,
                json={
                    "conference_id": "NeurIPS 2026",
                    "auth_token": "drf-tok",
                    "algolia": {
                        "app_id": "DF83EJF5BO",
                        "attendees_search_key": "key-1",
                        "attendees_index": "attendees-prod",
                    },
                },
            )
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
        bundle, msg = fetch_token_bundle_via_web_login("a@b.com", "pw", client=client)
        assert bundle is not None
        assert bundle["algolia"]["attendees_search_key"] == "key-1"
        assert ("POST", "/api/mobile/request-tokens/") in seen_paths
