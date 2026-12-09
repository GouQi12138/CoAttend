import importlib.util
from pathlib import Path


def _load_build_web_index():
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "build_web_index.py"
    spec = importlib.util.spec_from_file_location("build_web_index", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_build_compact_index_structure():
    mod = _load_build_web_index()
    raw = {
        "results": [
            {
                "id": 1001,
                "name": "Fast Attention",
                "eventtype": "Oral",
                "session": "Sydney Oral Session 1",
                "room_name": "Hall A",
                "poster_position": "",
                "virtualsite_url": "/virtual/2026/oral/1001",
                "authors": [
                    {"id": 11, "fullname": "Jane Doe", "institution": "MIT"},
                    {"id": 12, "fullname": "Wei Jia Chen", "institution": "Example Labs"},
                ],
            },
            {
                "id": 1002,
                "name": "Edge Decoding",
                "eventtype": "Poster",
                "session": "Paris Poster Session 2",
                "poster_position": "#P204",
                "authors": [{"id": 11, "fullname": "Jane Doe", "institution": "MIT"}],
            },
        ]
    }
    compact = mod.build_compact_index(raw, year=2026)
    assert compact["year"] == 2026
    assert compact["paper_count"] == 2
    assert compact["author_count"] == 2  # id 11 deduplicated across 2 papers
    assert compact["locations"] == {"Sydney": 1, "Paris": 1}
    assert compact["papers"][0][4] == "S"
    assert compact["papers"][1][4] == "P"
    assert compact["papers"][1][5] == "#P204"
