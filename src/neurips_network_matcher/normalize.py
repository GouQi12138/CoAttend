from __future__ import annotations

import re
import unicodedata

from rapidfuzz import fuzz

_SPECIAL_CHAR_MAP = str.maketrans(
    {
        "ø": "o",
        "Ø": "o",
        "ł": "l",
        "Ł": "l",
        "đ": "d",
        "Đ": "d",
        "ß": "ss",
        "æ": "ae",
        "Æ": "ae",
        "œ": "oe",
        "Œ": "oe",
        "ı": "i",
    }
)

_TITLE_PREFIX_RE = re.compile(
    r"^(?:dr|prof|professor|mr|mrs|ms|mx)\.?\s+",
    re.IGNORECASE,
)

_CREDENTIAL_SUFFIX_RE = re.compile(
    r"(?:,|\s)+\b(?:ph\.?\s*d\.?|m\.?\s*d\.?|m\.?\s*b\.?\s*a\.?|m\.?\s*s\.?|"
    r"m\.?\s*sc\.?|b\.?\s*s\.?|c\.?\s*f\.?\s*a\.?|p\.?\s*e\.?|jr\.?|sr\.?|ii|iii|iv)\b\.?$",
    re.IGNORECASE,
)

_PARENS_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]")

_LEGAL_SUFFIX_RE = re.compile(
    r"\b(?:inc|incorporated|llc|l\.l\.c|ltd|limited|corp|corporation|co|company|"
    r"gmbh|plc|s\.a\.s|s\.a|bv|b\.v|ag|pte)\b\.?",
    re.IGNORECASE,
)

_GENERIC_ORG_TOKENS = frozenset(
    {
        "university",
        "univ",
        "institute",
        "inst",
        "technology",
        "tech",
        "science",
        "sciences",
        "research",
        "lab",
        "labs",
        "laboratory",
        "laboratories",
        "center",
        "centre",
        "school",
        "college",
        "department",
        "dept",
        "faculty",
        "group",
        "team",
        "ai",
        "ml",
        "of",
        "the",
        "for",
        "and",
        "in",
        "at",
        "de",
        "du",
        "des",
        "la",
        "le",
        "et",
        "zu",
        "fur",
        "state",
        "national",
        "international",
        "global",
        "systems",
        "solutions",
        "technologies",
        "software",
        "engineering",
    }
)

# Canonical mappings for common ML academic & industry affiliations.
_ORG_ALIASES: dict[str, str] = {
    "mit": "massachusetts institute of technology",
    "mit csail": "massachusetts institute of technology",
    "csail": "massachusetts institute of technology",
    "cmu": "carnegie mellon university",
    "carnegie mellon": "carnegie mellon university",
    "uc berkeley": "university of california berkeley",
    "ucb": "university of california berkeley",
    "berkeley": "university of california berkeley",
    "ucla": "university of california los angeles",
    "ucsd": "university of california san diego",
    "uc san diego": "university of california san diego",
    "ucsb": "university of california santa barbara",
    "uci": "university of california irvine",
    "ucsf": "university of california san francisco",
    "uc davis": "university of california davis",
    "nyu": "new york university",
    "uiuc": "university of illinois urbana champaign",
    "university of illinois at urbana champaign": "university of illinois urbana champaign",
    "ut austin": "university of texas austin",
    "university of texas at austin": "university of texas austin",
    "uw": "university of washington",
    "georgia tech": "georgia institute of technology",
    "gatech": "georgia institute of technology",
    "caltech": "california institute of technology",
    "eth": "eth zurich",
    "ethz": "eth zurich",
    "eth zürich": "eth zurich",
    "epfl": "ecole polytechnique federale de lausanne",
    "ens": "ecole normale superieure",
    "tum": "technical university of munich",
    "tu munich": "technical university of munich",
    "lmu": "lmu munich",
    "ucl": "university college london",
    "imperial": "imperial college london",
    "nus": "national university of singapore",
    "pku": "peking university",
    "thu": "tsinghua university",
    "sjtu": "shanghai jiao tong university",
    "ustc": "university of science and technology of china",
    "cuhk": "chinese university of hong kong",
    "hku": "university of hong kong",
    "hkust": "hong kong university of science and technology",
    "kaist": "korea advanced institute of science and technology",
    "unsw": "university of new south wales",
    "uts": "university of technology sydney",
    "usyd": "university of sydney",
    "anu": "australian national university",
    "msr": "microsoft research",
    "msft": "microsoft",
    "fair": "meta",
    "meta fair": "meta",
    "meta ai": "meta",
    "facebook": "meta",
    "facebook ai": "meta",
    "facebook ai research": "meta",
    "deepmind": "google deepmind",
    "gdm": "google deepmind",
    "google brain": "google",
    "google research": "google",
    "aws": "amazon",
    "amazon web services": "amazon",
    "amazon science": "amazon",
    "ibm research": "ibm",
    "nvidia research": "nvidia",
    "apple ml": "apple",
    "apple machine learning": "apple",
    "mila quebec ai institute": "mila",
    "mila - quebec ai institute": "mila",
    "allen institute for ai": "ai2",
    "allenai": "ai2",
}

# Parent/brand groupings so e.g. "Google" and "Google DeepMind" or "Microsoft" and
# "Microsoft Research" are recognized as related affiliations.
_PARENT_BRANDS: dict[str, str] = {
    "google deepmind": "google",
    "google": "google",
    "microsoft research": "microsoft",
    "microsoft": "microsoft",
    "meta": "meta",
    "amazon": "amazon",
    "nvidia": "nvidia",
    "apple": "apple",
    "ibm": "ibm",
    "openai": "openai",
    "anthropic": "anthropic",
}


def strip_accents(text: str) -> str:
    if not text:
        return ""
    text = text.translate(_SPECIAL_CHAR_MAP)
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def normalize_name(raw: str) -> str:
    """Normalize a person's name for matching (accents, titles, credentials, emojis)."""
    if not raw:
        return ""
    s = strip_accents(str(raw)).strip()
    s = _PARENS_RE.sub(" ", s)
    # Remove emojis and punctuation except hyphens/apostrophes/word chars/spaces
    s = re.sub(r"[^\w\s'\-\.,]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()

    # Strip leading titles repeatedly (e.g. "Prof. Dr. Jane Doe")
    prev = None
    while prev != s:
        prev = s
        s = _TITLE_PREFIX_RE.sub("", s).strip()

    # Strip trailing credentials repeatedly (e.g. "Jane Doe, Ph.D., MBA")
    prev = None
    while prev != s:
        prev = s
        s = _CREDENTIAL_SUFFIX_RE.sub("", s).strip()

    # Replace hyphens/dots/commas/apostrophes with spaces so "Jean-Luc" matches "Jean Luc"
    s = re.sub(r"[\-.,'’]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def name_tokens(norm_name: str) -> list[str]:
    return [t for t in norm_name.split() if t]


def compare_names(name_a: str, name_b: str) -> tuple[float, str]:
    """Compare two person names and return (score 0..100, match_kind)."""
    na = normalize_name(name_a)
    nb = normalize_name(name_b)
    if not na or not nb:
        return 0.0, "none"

    if na == nb:
        return 100.0, "exact"

    ta = name_tokens(na)
    tb = name_tokens(nb)

    # Single-token names should only match exactly
    if len(ta) < 2 or len(tb) < 2:
        return (100.0, "exact") if na == nb else (0.0, "none")

    # Exact reversed 2-token order (common with East Asian names: "Wei Zhang" vs "Zhang Wei")
    if len(ta) == 2 and len(tb) == 2 and ta[0] == tb[1] and ta[1] == tb[0]:
        return 97.0, "reordered"

    # Space-split variant (e.g. "Weijia Chen" vs "Wei Jia Chen")
    collapsed_a = "".join(ta)
    collapsed_b = "".join(tb)
    if len(collapsed_a) >= 6 and collapsed_a == collapsed_b:
        return 98.0, "spacing_variant"
    if (
        len(collapsed_a) >= 6
        and ("".join(ta[1:]) + ta[0] == collapsed_b or ta[-1] + "".join(ta[:-1]) == collapsed_b)
    ):
        return 96.0, "reordered_spacing"

    # Middle name / middle initial match: same first & last token
    if ta[0] == tb[0] and ta[-1] == tb[-1]:
        mid_a = ta[1:-1]
        mid_b = tb[1:-1]
        if not mid_a or not mid_b:
            return 95.0, "middle_name"
        # Check if middle initials agree (e.g. "m" vs "michael")
        if all(
            a == b or a.startswith(b) or b.startswith(a)
            for a, b in zip(mid_a, mid_b, strict=False)
        ):
            return 96.0, "middle_initial"
        return 86.0, "same_first_last"

    # Reversed order with middle name (e.g. "Zhang, Wei J" -> "zhang wei j" vs "wei zhang")
    if (ta[0] == tb[-1] and ta[-1] == tb[0]) or (
        len(ta) >= 2 and len(tb) >= 2 and set(ta).issubset(set(tb))
    ) or set(tb).issubset(set(ta)):
        smaller, larger = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
        if len(smaller) >= 2 and set(smaller).issubset(set(larger)):
            return 93.0, "subset_tokens"

    # Fuzzy fallback for minor spelling differences / compound names
    score = float(fuzz.token_sort_ratio(na, nb))
    # Guard against short-name false positives (e.g. "wei li" vs "wei lu" has high ratio)
    if min(len(na), len(nb)) <= 8 and score < 95.0:
        return 0.0, "none"
    # Require either last names or first names to be very close
    last_sim = float(fuzz.ratio(ta[-1], tb[-1]))
    first_sim = float(fuzz.ratio(ta[0], tb[0]))
    cross_sim = min(float(fuzz.ratio(ta[0], tb[-1])), float(fuzz.ratio(ta[-1], tb[0])))
    if max(min(first_sim, last_sim), cross_sim) < 75.0:
        return 0.0, "none"

    return (score, "fuzzy") if score >= 85.0 else (0.0, "none")


def _clean_org_piece(raw: str) -> str:
    s = strip_accents(str(raw)).lower().strip()
    s = _PARENS_RE.sub(" ", s)
    s = re.sub(r"[^\w\s\-&]", " ", s)
    s = _LEGAL_SUFFIX_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if s in _ORG_ALIASES:
        return _ORG_ALIASES[s]
    return s


def split_affiliations(raw: str) -> list[str]:
    """Return normalized affiliation candidates (both whole string and split segments)."""
    if not raw or not str(raw).strip():
        return []
    import html as _html

    text = _html.unescape(str(raw)).strip()
    candidates: list[str] = []

    whole = _clean_org_piece(text)
    if whole:
        candidates.append(whole)

    # Also extract parenthetical acronyms like "Meta (FAIR)" or "Carnegie Mellon (CMU)"
    for paren in re.findall(r"\(([^)]+)\)", text):
        cleaned = _clean_org_piece(paren)
        if cleaned and cleaned not in candidates:
            candidates.append(cleaned)

    # Split multi-affiliation lists ("Inria, Ecole Normale Superieure", "UC Berkeley & Amazon")
    # Preserve "University of California, Berkeley" before comma-splitting
    uc_campuses = (
        r"berkeley|los angeles|san diego|santa barbara|irvine|davis|san francisco|santa cruz"
    )
    protected = re.sub(
        rf"(university of california)\s*,\s*({uc_campuses})",
        r"\1 \2",
        text,
        flags=re.IGNORECASE,
    )
    for part in re.split(r"[;,/|&]+", protected):
        cleaned = _clean_org_piece(part)
        if cleaned and cleaned not in candidates:
            candidates.append(cleaned)

    return candidates


def _distinctive_tokens(org: str) -> set[str]:
    tokens = [t for t in re.split(r"[\s\-&]+", org) if t]
    return {t for t in tokens if t not in _GENERIC_ORG_TOKENS and len(t) >= 2}


_ROLE_ONLY_WORDS = frozenset(
    {
        "phd",
        "ph.d",
        "student",
        "candidate",
        "researcher",
        "research",
        "scientist",
        "engineer",
        "developer",
        "professor",
        "prof",
        "assistant",
        "associate",
        "postdoc",
        "postdoctoral",
        "fellow",
        "intern",
        "staff",
        "senior",
        "principal",
        "lead",
        "manager",
        "director",
        "vp",
        "head",
        "chief",
        "founder",
        "cofounder",
        "co-founder",
        "ceo",
        "cto",
        "swe",
        "mle",
        "pm",
        "product",
        "software",
        "machine",
        "learning",
        "deep",
        "ai",
        "ml",
        "nlp",
        "cv",
        "llm",
        "data",
        "applied",
        "member",
        "technical",
        "mts",
        "architect",
        "consultant",
        "analyst",
        "lecturer",
        "faculty",
        "grad",
        "graduate",
        "undergraduate",
        "incoming",
        "visiting",
    }
)

_PREV_MARKER_RE = re.compile(
    r"\b(?:ex[\-\s]|formerly|prev(?:iously)?\.?|past|alum(?:nus|na|ni)?)\b.*",
    re.IGNORECASE,
)


def extract_company_from_headline(headline: str) -> str:
    """Best-effort extraction of current company/institution from a LinkedIn headline.

    Examples:
        "Senior Researcher at Microsoft Research | NeurIPS" -> "Microsoft Research"
        "PhD Student @ Stanford University (ex-Google)" -> "Stanford University"
        "Staff Research Scientist | Google DeepMind" -> "Google DeepMind"
    """
    if not headline or not headline.strip():
        return ""

    text = headline.strip()
    # Cut off trailing past-experience clauses like "(ex-Google)" or "| Formerly Meta"
    text_no_prev = _PREV_MARKER_RE.sub("", text).strip(" |·•-,;/()")
    if not text_no_prev:
        text_no_prev = text

    # 1. Explicit "at <Company>" or "@ <Company>"
    m = re.search(
        r"(?:\s+at\s+|\s*@\s*)([^|·•;\n\r()]+)",
        text_no_prev,
        flags=re.IGNORECASE,
    )
    if m:
        candidate = m.group(1).strip()
        # Trim trailing separator phrases like " - Machine Learning" or ", San Francisco"
        candidate = re.split(r"\s+[-—–]\s+|,\s+(?:ex|prev|formerly)", candidate, maxsplit=1)[0]
        candidate = _PREV_MARKER_RE.sub("", candidate).strip(" ,.-—–|·•;")
        if candidate and len(candidate) <= 80:
            return candidate

    # 2. Split on common headline separators ("|", "·", "•", "—") and pick org-like segment
    segments = [s.strip(" ()") for s in re.split(r"[|·•—–]+", text_no_prev) if s.strip()]
    if len(segments) >= 2:
        for seg in segments:
            if not seg or len(seg) > 80:
                continue
            cleaned_seg = _clean_org_piece(seg)
            if cleaned_seg in _ORG_ALIASES or cleaned_seg in _PARENT_BRANDS:
                return seg
            words = [w.lower().strip(".,") for w in re.split(r"[\s/]+", seg) if w.strip(".,")]
            if not words:
                continue
            # If segment is NOT purely role words, treat it as an organization/institution
            non_role = [w for w in words if w not in _ROLE_ONLY_WORDS and len(w) >= 2]
            if non_role and len(non_role) >= len(words) / 2:
                return seg

    return ""


def compare_affiliations(aff_a: str, aff_b: str) -> tuple[float, bool]:
    """Compare two affiliation/company strings; return (score 0..100, is_match)."""
    cands_a = split_affiliations(aff_a)
    cands_b = split_affiliations(aff_b)
    if not cands_a or not cands_b:
        return 0.0, False

    best = 0.0
    for a in cands_a:
        for b in cands_b:
            if a == b:
                return 100.0, True

            # Parent-brand match (e.g. "microsoft" <-> "microsoft research")
            pa = _PARENT_BRANDS.get(a)
            pb = _PARENT_BRANDS.get(b)
            if pa and pb and pa == pb:
                best = max(best, 95.0)
                continue

            # Distinctive-token matching (prevents "Stanford University" == "Harvard University")
            da = _distinctive_tokens(a)
            db = _distinctive_tokens(b)
            if not da or not db:
                continue

            if da == db:
                best = max(best, 95.0)
                continue

            # Subset of distinctive tokens (e.g. {"stanford"} subset of {"stanford", "ai"})
            smaller, larger = (da, db) if len(da) <= len(db) else (db, da)
            if smaller.issubset(larger) and any(len(t) >= 3 for t in smaller):
                # Extra guard: if single short word matched inside a multi-word org, check ratio
                if len(smaller) == 1 and len(larger) >= 3:
                    best = max(best, 80.0)
                else:
                    best = max(best, 90.0)
                continue

            # Fuzzy compare distinctive strings
            sa = " ".join(sorted(da))
            sb = " ".join(sorted(db))
            ratio = float(fuzz.token_sort_ratio(sa, sb))
            if ratio >= 82.0 and min(len(sa), len(sb)) >= 4:
                best = max(best, ratio)

    return best, best >= 80.0
