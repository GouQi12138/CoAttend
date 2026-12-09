from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .models import AuthorRecord, Contact, DirectoryAttendee, MatchResult
from .normalize import (
    compare_affiliations,
    compare_names,
    extract_company_from_headline,
    normalize_name,
)
from .sources.neurips_directory import AlgoliaDirectoryClient
from .sources.neurips_papers import NeuripsPapersIndex

_CONFIDENCE_ORDER = {"high": 0, "medium": 1, "low": 2}


@dataclass
class MatchOptions:
    min_name_score: float = 88.0
    fuzzy_papers: bool = True
    include_low: bool = True
    locations: set[str] | None = None


def _contact_org_candidates(contact: Contact) -> list[str]:
    orgs: list[str] = []
    if contact.company.strip():
        orgs.append(contact.company.strip())
    if contact.position.strip():
        inferred = extract_company_from_headline(contact.position)
        if inferred and inferred not in orgs:
            orgs.append(inferred)
    return orgs


def _best_affiliation_match(contact: Contact, target_affiliations: list[str]) -> tuple[float, bool]:
    orgs = _contact_org_candidates(contact)
    if not orgs or not target_affiliations:
        return 0.0, False
    best_score = 0.0
    matched = False
    for org in orgs:
        for target in target_affiliations:
            if not target:
                continue
            s, ok = compare_affiliations(org, target)
            if s > best_score:
                best_score = s
            if ok:
                matched = True
    return best_score, matched


def _pick_best_author(
    contact: Contact,
    candidates: list[tuple[AuthorRecord, float, str]],
) -> tuple[AuthorRecord | None, float, str, float, bool, int]:
    """Select the best matching AuthorRecord, disambiguating homonyms via institution."""
    if not candidates:
        return None, 0.0, "none", 0.0, False, 0

    scored: list[tuple[bool, float, float, int, AuthorRecord, str]] = []
    for rec, name_score, name_kind in candidates:
        best_aff_score, aff_ok = _best_affiliation_match(contact, rec.institutions)
        scored.append((aff_ok, name_score, best_aff_score, len(rec.papers), rec, name_kind))

    scored.sort(key=lambda x: (x[0], x[1], x[2], x[3]), reverse=True)
    best_aff_ok, best_name_score, best_aff_score, _, best_rec, best_kind = scored[0]

    # Count distinct author IDs tying on strong name match without affiliation proof.
    top_name_peers = [
        row for row in scored if row[1] >= max(93.0, best_name_score - 2.0)
    ]
    ambig_count = len(top_name_peers) if (not best_aff_ok and len(top_name_peers) > 1) else 0
    return best_rec, best_name_score, best_kind, best_aff_score, best_aff_ok, ambig_count


def _pick_best_directory(
    contact: Contact,
    hits: list[DirectoryAttendee],
    min_name_score: float,
    locations: set[str] | None = None,
) -> tuple[DirectoryAttendee | None, float, str, float, bool, int]:
    """Select the best matching Algolia DirectoryAttendee for a contact."""
    loc_filter = {loc.strip().lower() for loc in locations if loc.strip()} if locations else None
    scored: list[tuple[bool, float, float, DirectoryAttendee, str]] = []
    for att in hits:
        if loc_filter and att.location and att.location.lower() not in loc_filter:
            continue
        name_score, name_kind = compare_names(contact.full_name, att.full_name)
        if name_score < min_name_score:
            continue
        aff_score, aff_ok = _best_affiliation_match(
            contact, [att.affiliation] if att.affiliation else []
        )
        scored.append((aff_ok, name_score, aff_score, att, name_kind))

    if not scored:
        return None, 0.0, "none", 0.0, False, 0

    scored.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    best_aff_ok, best_name_score, best_aff_score, best_att, best_kind = scored[0]

    # Count distinct visible people sharing the same strong name match
    same_name_peers = [
        row for row in scored if row[1] >= max(93.0, best_name_score - 2.0)
    ]
    ambig_count = len(same_name_peers) if (not best_aff_ok and len(same_name_peers) > 1) else 0
    return best_att, best_name_score, best_kind, best_aff_score, best_aff_ok, ambig_count


def _classify_confidence(
    *,
    has_directory: bool,
    has_paper: bool,
    name_score: float,
    aff_matched: bool,
    ambig_count: int,
    has_contact_company: bool,
) -> tuple[str, str]:
    reasons: list[str] = []
    if has_directory and has_paper:
        reasons.append("matched in App Directory + Paper Authors")
    elif has_directory:
        reasons.append("matched in App Directory")
    else:
        reasons.append("matched in Paper Authors")

    if aff_matched:
        reasons.append("affiliation confirmed")
        if name_score >= 93.0:
            return "high", "; ".join(reasons)
        return "medium", "; ".join(reasons + ["fuzzy name"])

    if ambig_count > 1:
        reasons.append(f"{ambig_count} NeurIPS profiles share this name; affiliation unconfirmed")
        return "low", "; ".join(reasons)

    if has_directory and has_paper and name_score >= 95.0:
        reasons.append("unique match across both sources (affiliation differs/missing)")
        return "high", "; ".join(reasons)

    if name_score >= 93.0:
        note = "affiliation differs or missing" if has_contact_company else "no company in contact"
        reasons.append(note)
        return "medium", "; ".join(reasons)

    reasons.append("fuzzy name only; affiliation unconfirmed")
    return "low", "; ".join(reasons)


def match_contacts(
    contacts: list[Contact],
    *,
    papers_index: NeuripsPapersIndex | None = None,
    directory_client: AlgoliaDirectoryClient | None = None,
    options: MatchOptions | None = None,
    on_progress: Callable[[int, int, Contact], None] | None = None,
) -> list[MatchResult]:
    """Compute the intersection between contacts and NeurIPS sources."""
    if papers_index is None and directory_client is None:
        raise ValueError(
            "At least one NeurIPS data source (papers_index or directory_client) is required."
        )

    opts = options or MatchOptions()
    results: list[MatchResult] = []
    total = len(contacts)

    for idx, contact in enumerate(contacts, start=1):
        if on_progress:
            on_progress(idx, total, contact)

        if not normalize_name(contact.full_name):
            continue

        dir_match: DirectoryAttendee | None = None
        dir_name_score = 0.0
        dir_kind = "none"
        dir_aff_score = 0.0
        dir_aff_ok = False
        dir_ambig_count = 0

        if directory_client is not None:
            hits = directory_client.search_person(contact.full_name, limit=20)
            (
                dir_match,
                dir_name_score,
                dir_kind,
                dir_aff_score,
                dir_aff_ok,
                dir_ambig_count,
            ) = _pick_best_directory(
                contact, hits, opts.min_name_score, locations=opts.locations
            )

        author_match: AuthorRecord | None = None
        pap_name_score = 0.0
        pap_kind = "none"
        pap_aff_score = 0.0
        pap_aff_ok = False
        pap_ambig_count = 0

        if papers_index is not None:
            candidates = papers_index.find_candidates(
                contact.full_name,
                fuzzy=opts.fuzzy_papers,
                min_name_score=opts.min_name_score,
            )
            (
                author_match,
                pap_name_score,
                pap_kind,
                pap_aff_score,
                pap_aff_ok,
                pap_ambig_count,
            ) = _pick_best_author(contact, candidates)

        if dir_match is None and author_match is None:
            continue

        # If one source is confirmed by contact company and the other is an ambiguous homonym
        # with an unrelated affiliation (and no shared paper_id in authorships), don't attach
        # the wrong homonym's data.
        if dir_match is not None and author_match is not None:
            cross_aff_ok = False
            if isinstance(dir_match.authorships, list) and dir_match.authorships:
                dir_paper_ids = {str(pid) for pid in dir_match.authorships}
                author_paper_ids = {p.paper_id for p in author_match.papers}
                if dir_paper_ids & author_paper_ids:
                    cross_aff_ok = True
            if not cross_aff_ok and dir_match.affiliation:
                for inst in author_match.institutions:
                    _, ok = compare_affiliations(dir_match.affiliation, inst)
                    if ok:
                        cross_aff_ok = True
                        break
            if dir_aff_ok and not pap_aff_ok and pap_ambig_count > 1 and not cross_aff_ok:
                author_match = None
                pap_name_score = 0.0
                pap_aff_score = 0.0
                pap_ambig_count = 0
            elif pap_aff_ok and not dir_aff_ok and dir_ambig_count > 1 and not cross_aff_ok:
                dir_match = None
                dir_name_score = 0.0
                dir_aff_score = 0.0
                dir_ambig_count = 0

        sources: list[str] = []
        if dir_match is not None:
            sources.append("app_directory")
        if author_match is not None:
            sources.append("paper_author")

        name_score = max(dir_name_score, pap_name_score)
        name_kind = dir_kind if dir_name_score >= pap_name_score else pap_kind
        aff_score = max(dir_aff_score, pap_aff_score)
        aff_matched = dir_aff_ok or pap_aff_ok
        ambig_count = 0 if aff_matched else max(dir_ambig_count, pap_ambig_count)
        ambiguous = ambig_count > 1

        confidence, reason = _classify_confidence(
            has_directory=dir_match is not None,
            has_paper=author_match is not None,
            name_score=name_score,
            aff_matched=aff_matched,
            ambig_count=ambig_count,
            has_contact_company=bool(_contact_org_candidates(contact)),
        )

        if confidence == "low" and not opts.include_low:
            continue

        locations: list[str] = []
        if dir_match and dir_match.location:
            locations.append(dir_match.location)
        if author_match:
            for loc in author_match.locations:
                if loc not in locations:
                    locations.append(loc)

        results.append(
            MatchResult(
                contact=contact,
                confidence=confidence,  # type: ignore[arg-type]
                match_sources=sources,
                name_score=round(name_score, 1),
                name_match_kind=name_kind,
                affiliation_score=round(aff_score, 1),
                affiliation_matched=aff_matched,
                ambiguous_name=ambiguous,
                reason=reason,
                directory_match=dir_match,
                author_match=author_match,
                locations=locations,
            )
        )

    results.sort(
        key=lambda r: (
            _CONFIDENCE_ORDER[r.confidence],
            0 if len(r.match_sources) == 2 else (1 if "app_directory" in r.match_sources else 2),
            -r.affiliation_score,
            -r.name_score,
            r.contact.full_name.lower(),
        )
    )
    return results
