"""Phase 1 data loading and cleaning tests."""

import pathlib

from src.ingestion.load_and_clean import (
    DEFAULT_DATASET_PATH,
    DEFAULT_OUTPUT_PATH,
    DEFAULT_SUMMARY_PATH,
    load_and_clean_dataset,
)


def test_phase1_load_and_clean_outputs_valid_3000_records() -> None:
    canonical, summary = load_and_clean_dataset(
        dataset_path=DEFAULT_DATASET_PATH,
        output_path=DEFAULT_OUTPUT_PATH,
        summary_path=DEFAULT_SUMMARY_PATH,
    )

    assert len(canonical) == 3000
    assert summary["total_records"] == 3000
    assert summary["type_counts"] == {"Movie": 2477, "Series": 523}
    assert len(summary["language_counts"]) == 10

    # EC-005 & EC-006: certification_in normalized, no empty or trailing spaces
    for rec in canonical.values():
        assert rec["certification_in"] != ""
        assert rec["certification_in"] == rec["certification_in"].strip()
        assert rec["certification_in"] != "U/A"
    assert summary["certification_counts"]["Unknown"] == 1226

    # Check specific known records & types
    iron_man = canonical["m_1726"]
    assert iron_man["title"] == "Iron Man"
    assert iron_man["release_year"] == 2008
    assert iron_man["runtime_min"] == 126
    assert iron_man["free_to_watch"] is False
    assert "JioHotstar" in iron_man["streaming_in"]
    assert iron_man["data_as_of"] == "2026-11-21"

    assert pathlib.Path(DEFAULT_OUTPUT_PATH).exists()
    assert pathlib.Path(DEFAULT_SUMMARY_PATH).exists()
