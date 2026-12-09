from pathlib import Path

from neurips_network_matcher.contacts import load_contacts
from neurips_network_matcher.matcher import match_contacts
from neurips_network_matcher.models import Contact
from neurips_network_matcher.sources.linkedin_browser import (
    LinkedInConnection,
    find_system_browser,
    is_connections_api_url,
    merge_connections,
    parse_voyager_connections_payload,
    write_linkedin_connections_csv,
)
from neurips_network_matcher.sources.neurips_papers import NeuripsPapersIndex


def test_is_connections_api_url_filters_noise():
    assert is_connections_api_url(
        "https://www.linkedin.com/voyager/api/graphql?queryId=voyagerRelationshipsDashConnections.abc"
    )
    assert is_connections_api_url(
        "https://www.linkedin.com/voyager/api/relationships/dash/connections?count=40"
    )
    assert not is_connections_api_url(
        "https://www.linkedin.com/voyager/api/graphql?queryId=voyagerRelationshipsDashPymk.xyz"
    )
    assert not is_connections_api_url(
        "https://www.linkedin.com/voyager/api/relationships/invitationsSummary"
    )


def test_parse_voyager_normalized_payload_resolves_only_connections():
    payload = {
        "included": [
            # Logged-in user's own profile (NOT referenced by any Connection item)
            {
                "$type": "com.linkedin.voyager.dash.identity.profile.Profile",
                "entityUrn": "urn:li:fsd_profile:SELF",
                "firstName": "Myself",
                "lastName": "Owner",
                "publicIdentifier": "myself-owner",
                "headline": "Engineer at SelfCorp",
            },
            # Actual 1st-degree connection profile
            {
                "$type": "com.linkedin.voyager.dash.identity.profile.Profile",
                "entityUrn": "urn:li:fsd_profile:AAA",
                "firstName": "Jane",
                "lastName": "Doe",
                "publicIdentifier": "jane-doe-ai",
                "headline": "Research Scientist at Google DeepMind (ex-Meta)",
            },
            {
                "$type": "com.linkedin.voyager.dash.relationships.Connection",
                "entityUrn": "urn:li:fsd_connection:1",
                "*connectedMember": "urn:li:fsd_profile:AAA",
                "createdAt": 1735689600000,  # 2025-01-01 UTC
            },
        ]
    }
    conns = parse_voyager_connections_payload(payload)
    assert len(conns) == 1
    assert conns[0].slug == "jane-doe-ai"
    assert conns[0].full_name == "Jane Doe"
    assert conns[0].company == "Google DeepMind"
    assert conns[0].connected_on == "2025-01-01"


def test_merge_and_roundtrip_csv_and_headline_affiliation_matching(tmp_path: Path):
    store: dict[str, LinkedInConnection] = {}
    # First DOM adds a record with minimal info
    merge_connections(
        store,
        [
            LinkedInConnection(
                slug="felix-moreau",
                full_name="Felix Moreau",
                headline="PhD Student at Inria",
                from_network=False,
            )
        ],
    )
    # Then Voyager network enriches it with cleaner headline + exact connected_on date
    merge_connections(
        store,
        [
            LinkedInConnection(
                slug="felix-moreau",
                full_name="Félix Moreau",
                first_name="Félix",
                last_name="Moreau",
                headline="PhD Researcher @ Inria (ex-Startup)",
                connected_on="2025-10-01",
                from_network=True,
            )
        ],
    )
    assert len(store) == 1
    c = store["felix-moreau"]
    assert c.company == "Inria"
    assert c.connected_on == "2025-10-01"

    out_csv = write_linkedin_connections_csv(list(store.values()), tmp_path / "Connections.csv")
    loaded = load_contacts(out_csv)
    assert len(loaded) == 1
    assert loaded[0].full_name == "Félix Moreau"
    assert loaded[0].company == "Inria"
    assert loaded[0].source == "linkedin"

    # Also verify matcher extracts company from Position when Company column is blank
    papers_idx = NeuripsPapersIndex.from_raw(
        {
            "results": [
                {
                    "id": 1,
                    "name": "Paper X",
                    "session": "Sydney Poster Session 1",
                    "authors": [
                        {"id": 10, "fullname": "Yang Liu", "institution": "Stanford University"},
                        {"id": 20, "fullname": "Yang Liu", "institution": "Microsoft Research"},
                    ],
                }
            ]
        }
    )
    matches = match_contacts(
        [Contact(full_name="Yang Liu", company="", position="PhD Candidate @ Stanford University")],
        papers_index=papers_idx,
    )
    assert len(matches) == 1
    assert matches[0].confidence == "high"
    assert matches[0].affiliation_matched is True
    assert matches[0].author_match is not None
    assert matches[0].author_match.institutions == ["Stanford University"]


def test_find_system_browser_macos_discovers_arc_and_user_applications(monkeypatch, tmp_path):
    fake_home = tmp_path / "home"
    arc_bin = fake_home / "Applications" / "Arc.app" / "Contents" / "MacOS" / "Arc"
    arc_bin.parent.mkdir(parents=True)
    arc_bin.write_text("", encoding="utf-8")

    monkeypatch.setattr("neurips_network_matcher.sources.linkedin_browser.sys.platform", "darwin")
    monkeypatch.setattr(
        "neurips_network_matcher.sources.linkedin_browser.os.path.expanduser",
        lambda p: str(fake_home / p[2:]) if p.startswith("~/") else p,
    )
    orig_exists = Path.exists

    def fake_exists(self: Path) -> bool:
        if str(self).startswith("/Applications") or str(self).startswith("/opt/homebrew"):
            return False
        return orig_exists(self)

    monkeypatch.setattr(Path, "exists", fake_exists)
    found = find_system_browser("auto")
    assert Path(found) == arc_bin
