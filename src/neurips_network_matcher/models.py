from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

ConfidenceLevel = Literal["high", "medium", "low"]


@dataclass
class Contact:
    full_name: str
    first_name: str = ""
    last_name: str = ""
    company: str = ""
    position: str = ""
    email: str = ""
    profile_url: str = ""
    connected_on: str = ""
    source: str = "csv"


@dataclass
class DirectoryAttendee:
    id: str
    full_name: str
    affiliation: str = ""
    affiliation_type: str = ""
    country: str = ""
    location: str = ""
    pronoun: str = ""
    user_id: str | int | None = None
    authorships: list[str] | int | None = None
    visible: bool = True


@dataclass
class PaperAppearance:
    paper_id: str
    title: str
    event_type: str = ""
    decision: str = ""
    session: str = ""
    location: str = ""
    room_name: str = ""
    poster_position: str = ""
    start_time: str = ""
    paper_url: str = ""
    virtual_url: str = ""
    author_name: str = ""
    author_institution: str = ""


@dataclass
class AuthorRecord:
    key: str
    full_name: str
    author_ids: list[str] = field(default_factory=list)
    institutions: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    papers: list[PaperAppearance] = field(default_factory=list)


@dataclass
class MatchResult:
    contact: Contact
    confidence: ConfidenceLevel
    match_sources: list[str]
    name_score: float
    name_match_kind: str
    affiliation_score: float
    affiliation_matched: bool
    ambiguous_name: bool
    reason: str
    directory_match: DirectoryAttendee | None = None
    author_match: AuthorRecord | None = None
    locations: list[str] = field(default_factory=list)

    @property
    def matched_name(self) -> str:
        if self.directory_match and self.directory_match.full_name:
            return self.directory_match.full_name
        if self.author_match and self.author_match.full_name:
            return self.author_match.full_name
        return ""

    @property
    def matched_affiliations(self) -> list[str]:
        affs: list[str] = []
        if self.directory_match and self.directory_match.affiliation:
            affs.append(self.directory_match.affiliation)
        if self.author_match:
            for inst in self.author_match.institutions:
                if inst and inst not in affs:
                    affs.append(inst)
        return affs
