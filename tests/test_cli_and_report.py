import csv
import json
from pathlib import Path

from neurips_network_matcher.cli import main


def test_cli_match_exports_csv_json_and_html(tmp_path: Path):
    papers_json = tmp_path / "papers.json"
    papers_json.write_text(
        json.dumps(
            {
                "results": [
                    {
                        "id": 500,
                        "name": "Scaling Agents <Safely>",
                        "eventtype": "Poster",
                        "decision": "Accept (poster)",
                        "session": "Sydney Poster Session 3",
                        "poster_position": "#S101",
                        "virtualsite_url": "/virtual/2026/poster/500",
                        "authors": [
                            {
                                "id": 42,
                                "fullname": "Félix Moreau",
                                "institution": "Inria",
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    contacts_csv = tmp_path / "Connections.csv"
    contacts_csv.write_text(
        "Notes:\nLinkedIn export\n\n"
        "First Name,Last Name,URL,Email Address,Company,Position,Connected On\n"
        "Felix,Moreau,https://www.linkedin.com/in/fmoreau,,Inria,Researcher,2025-10-01\n",
        encoding="utf-8",
    )

    out_csv = tmp_path / "matches.csv"
    out_json = tmp_path / "matches.json"
    out_html = tmp_path / "report.html"

    rc = main(
        [
            "match",
            "--contacts",
            str(contacts_csv),
            "--source",
            "papers",
            "--papers-file",
            str(papers_json),
            "--location",
            "sydney",
            "--out",
            str(out_csv),
            "--json",
            str(out_json),
            "--html",
            str(out_html),
        ]
    )
    assert rc == 0

    # Verify CSV
    with open(out_csv, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1
    assert rows[0]["confidence"] == "high"
    assert rows[0]["neurips_name"] == "Félix Moreau"
    assert rows[0]["locations"] == "Sydney"

    # Verify JSON
    jdata = json.loads(out_json.read_text(encoding="utf-8"))
    assert jdata["total_matches"] == 1
    assert jdata["matches"][0]["papers"][0]["poster_position"] == "#S101"

    # Verify HTML escapes angle brackets cleanly and includes CoAttend bilingual UI
    html_text = out_html.read_text(encoding="utf-8")
    assert "Scaling Agents &lt;Safely&gt;" in html_text
    assert "https://www.linkedin.com/in/fmoreau" in html_text
    assert "CoAttend · NeurIPS 2026" in html_text
    assert "参会人脉交集报告" in html_text
    assert 'id="langToggle"' in html_text
