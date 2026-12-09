from pathlib import Path

import pytest

from neurips_network_matcher.contacts import load_contacts


def test_load_linkedin_connections_csv_with_notes_preamble(tmp_path: Path):
    csv_file = tmp_path / "Connections.csv"
    csv_file.write_text(
        "\ufeffNotes:\n"
        '"When exporting your connection data, you may notice missing emails."\n'
        "\n"
        "First Name,Last Name,URL,Email Address,Company,Position,Connected On\n"
        "Félix,Moreau,https://www.linkedin.com/in/fmoreau,,Inria,PhD,01 Oct 2025\n"
        "Félix,Moreau,https://www.linkedin.com/in/fmoreau,,Inria,PhD,01 Oct 2025\n"
        "Jane,Doe,https://www.linkedin.com/in/janedoe,jane@example.com,"
        "Microsoft Research,Researcher,12 Nov 2025\n",
        encoding="utf-8",
    )

    contacts = load_contacts(csv_file)
    assert len(contacts) == 2
    assert contacts[0].full_name == "Félix Moreau"
    assert contacts[0].company == "Inria"
    assert contacts[0].profile_url == "https://www.linkedin.com/in/fmoreau"
    assert contacts[0].source == "linkedin"
    assert contacts[1].email == "jane@example.com"


def test_load_google_contacts_and_txt_and_json(tmp_path: Path):
    gcsv = tmp_path / "google.csv"
    gcsv.write_text(
        "First Name,Middle Name,Last Name,Organization Name,Organization Title,E-mail 1 - Value\n"
        "John,M.,Smith,Stanford University,Professor,jsmith@stanford.edu\n",
        encoding="utf-8",
    )
    g_contacts = load_contacts(gcsv)
    assert len(g_contacts) == 1
    assert g_contacts[0].full_name == "John M. Smith"
    assert g_contacts[0].company == "Stanford University"

    txt = tmp_path / "friends.txt"
    txt.write_text("# comment\nAlice Chen, Google DeepMind\nBob Wang\n", encoding="utf-8")
    t_contacts = load_contacts(txt)
    assert [(c.full_name, c.company) for c in t_contacts] == [
        ("Alice Chen", "Google DeepMind"),
        ("Bob Wang", ""),
    ]

    js = tmp_path / "contacts.json"
    js.write_text(
        '{"contacts": [{"name": "Ada Lovelace", "affiliation": "MIT"}, "Grace Hopper"]}',
        encoding="utf-8",
    )
    j_contacts = load_contacts(js)
    assert [(c.full_name, c.company) for c in j_contacts] == [
        ("Ada Lovelace", "MIT"),
        ("Grace Hopper", ""),
    ]


def test_load_csv_missing_name_columns_raises(tmp_path: Path):
    bad = tmp_path / "bad.csv"
    bad.write_text("col_a,col_b\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Could not find Name"):
        load_contacts(bad)
