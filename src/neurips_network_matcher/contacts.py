from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from .models import Contact

_FULL_NAME_COLS = {"name", "full name", "full_name", "fullname", "display name"}
_FIRST_NAME_COLS = {"first name", "firstname", "first_name", "given name"}
_MIDDLE_NAME_COLS = {"middle name", "middlename", "middle_name"}
_LAST_NAME_COLS = {"last name", "lastname", "last_name", "surname", "family name"}
_COMPANY_COLS = {
    "company",
    "current company",
    "organization",
    "organization name",
    "organization 1 - name",
    "org",
    "affiliation",
    "institution",
    "employer",
}
_POSITION_COLS = {
    "position",
    "title",
    "job title",
    "role",
    "organization title",
    "organization 1 - title",
}
_EMAIL_COLS = {"email", "email address", "e-mail", "e-mail 1 - value", "email_address"}
_URL_COLS = {"url", "linkedin url", "linkedin", "profile url", "profile_url", "website"}
_CONNECTED_COLS = {"connected on", "connected_on", "date"}


def _detect_header_index(lines: list[str], max_scan: int = 15) -> int:
    """Locate the true CSV header row (skips LinkedIn's multi-line Notes preamble)."""
    for idx, line in enumerate(lines[:max_scan]):
        stripped = line.lstrip("\ufeff").strip()
        if not stripped:
            continue
        try:
            cols = next(csv.reader([stripped]))
        except csv.Error:
            continue
        lower_cols = {c.strip().lower() for c in cols if c.strip()}
        has_full = bool(lower_cols & _FULL_NAME_COLS)
        has_split = bool(lower_cols & _FIRST_NAME_COLS) and bool(lower_cols & _LAST_NAME_COLS)
        if has_full or has_split:
            return idx
    return 0


def _pick(row: dict[str, str], aliases: set[str]) -> str:
    for k, v in row.items():
        if k and k.strip().lower() in aliases and v:
            return v.strip()
    return ""


def _split_name(full_name: str) -> tuple[str, str]:
    parts = full_name.strip().split()
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return " ".join(parts[:-1]), parts[-1]


def load_contacts_csv(path: Path, source_label: str | None = None) -> list[Contact]:
    """Load contacts from LinkedIn Connections.csv, Google Contacts CSV, or generic CSV."""
    raw_text = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = raw_text.splitlines()
    if not lines:
        return []

    header_idx = _detect_header_index(lines)
    csv_body = "\n".join(lines[header_idx:])
    reader = csv.DictReader(io.StringIO(csv_body))

    if not reader.fieldnames:
        return []

    lower_fields = {f.strip().lower() for f in reader.fieldnames if f}
    if not (
        (lower_fields & _FULL_NAME_COLS)
        or ((lower_fields & _FIRST_NAME_COLS) and (lower_fields & _LAST_NAME_COLS))
    ):
        raise ValueError(
            f"Could not find Name or First Name + Last Name columns in {path}. "
            f"Found columns: {reader.fieldnames}"
        )

    is_linkedin = "connected on" in lower_fields and "url" in lower_fields
    label = source_label or ("linkedin" if is_linkedin else path.stem)

    contacts: list[Contact] = []
    seen_keys: set[tuple[str, str]] = set()

    for row in reader:
        full_name = _pick(row, _FULL_NAME_COLS)
        first = _pick(row, _FIRST_NAME_COLS)
        middle = _pick(row, _MIDDLE_NAME_COLS)
        last = _pick(row, _LAST_NAME_COLS)

        if not full_name:
            parts = [p for p in (first, middle, last) if p]
            full_name = " ".join(parts).strip()
        elif not first and not last:
            first, last = _split_name(full_name)

        if not full_name:
            continue

        company = _pick(row, _COMPANY_COLS)
        position = _pick(row, _POSITION_COLS)
        email = _pick(row, _EMAIL_COLS)
        url = _pick(row, _URL_COLS)
        connected_on = _pick(row, _CONNECTED_COLS)

        dedup_key = (full_name.lower(), company.lower())
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        contacts.append(
            Contact(
                full_name=full_name,
                first_name=first,
                last_name=last,
                company=company,
                position=position,
                email=email,
                profile_url=url,
                connected_on=connected_on,
                source=label,
            )
        )
    return contacts


def load_contacts_json(path: Path, source_label: str | None = None) -> list[Contact]:
    """Load contacts from a JSON list of objects or strings."""
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(raw, dict):
        for key in ("contacts", "items", "people", "results"):
            if isinstance(raw.get(key), list):
                raw = raw[key]
                break
    if not isinstance(raw, list):
        raise ValueError(f"Expected a JSON list of contacts in {path}")

    label = source_label or path.stem
    contacts: list[Contact] = []
    for item in raw:
        if isinstance(item, str):
            name = item.strip()
            if not name:
                continue
            first, last = _split_name(name)
            contacts.append(Contact(full_name=name, first_name=first, last_name=last, source=label))
        elif isinstance(item, dict):
            str_row = {str(k): "" if v is None else str(v) for k, v in item.items()}
            full_name = _pick(str_row, _FULL_NAME_COLS)
            first = _pick(str_row, _FIRST_NAME_COLS)
            last = _pick(str_row, _LAST_NAME_COLS)
            if not full_name:
                full_name = " ".join(p for p in (first, last) if p).strip()
            if not full_name:
                continue
            if not first and not last:
                first, last = _split_name(full_name)
            contacts.append(
                Contact(
                    full_name=full_name,
                    first_name=first,
                    last_name=last,
                    company=_pick(str_row, _COMPANY_COLS),
                    position=_pick(str_row, _POSITION_COLS),
                    email=_pick(str_row, _EMAIL_COLS),
                    profile_url=_pick(str_row, _URL_COLS),
                    connected_on=_pick(str_row, _CONNECTED_COLS),
                    source=label,
                )
            )
    return contacts


def load_contacts_txt(path: Path, source_label: str | None = None) -> list[Contact]:
    """Load contacts from a plain text file: 'Name' or 'Name, Company' per line."""
    label = source_label or path.stem
    contacts: list[Contact] = []
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "," in line:
            name_part, company_part = line.split(",", 1)
            full_name = name_part.strip()
            company = company_part.strip()
        else:
            full_name = line
            company = ""
        if not full_name:
            continue
        first, last = _split_name(full_name)
        contacts.append(
            Contact(
                full_name=full_name,
                first_name=first,
                last_name=last,
                company=company,
                source=label,
            )
        )
    return contacts


def load_contacts(path: str | Path, source_label: str | None = None) -> list[Contact]:
    """Load contacts from CSV (LinkedIn / Google / generic), JSON, or TXT."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Contacts file not found: {p}")
    ext = p.suffix.lower()
    if ext == ".json":
        return load_contacts_json(p, source_label=source_label)
    if ext == ".txt":
        return load_contacts_txt(p, source_label=source_label)
    return load_contacts_csv(p, source_label=source_label)
