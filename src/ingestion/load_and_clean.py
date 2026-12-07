"""Phase 1: Load, validate, and clean the Movie Buddy dataset.

Supports both:
1. A 4-sheet OOXML .xlsx workbook (Titles, Where to watch, Data dictionary, Sources and credits)
   parsed with Python's built-in zipfile + xml.etree.ElementTree (no openpyxl required).
2. A UTF-8 TSV export (current format of data/movie_buddy_starter_3000.xlsx on disk).
"""

from __future__ import annotations

import csv
import json
import os
import pathlib
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from typing import Any

from dotenv import load_dotenv

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent.parent
DEFAULT_DATASET_PATH = ROOT_DIR / "data" / "movie_buddy_starter_3000.xlsx"
DEFAULT_OUTPUT_PATH = ROOT_DIR / "data" / "processed" / "titles_canonical.json"
DEFAULT_SUMMARY_PATH = ROOT_DIR / "data" / "processed" / "data_quality_summary.json"

OOXML_NS = {
    "main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}

INT_FIELDS = ("release_year", "runtime_min", "seasons", "episodes", "vote_count")
FLOAT_FIELDS = ("binge_hours", "rating", "popularity")
BOOL_FIELDS = ("free_to_watch", "has_plot")
CSV_LIST_FIELDS = (
    "origin_country",
    "genres",
    "keywords",
    "mood",
    "themes",
    "watch_with",
    "content_notes",
    "director_or_creator",
    "top_cast",
    "streaming_in",
)


def _col_to_idx(col_str: str) -> int:
    idx = 0
    for ch in col_str:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return idx - 1


def _parse_cell_ref(ref: str) -> int:
    return _col_to_idx("".join(ch for ch in ref if ch.isalpha()))


def _is_ooxml_xlsx(path: pathlib.Path) -> bool:
    with open(path, "rb") as f:
        return f.read(4) == b"PK\x03\x04"


def _read_ooxml_sheets(path: pathlib.Path) -> dict[str, list[dict[str, str]]]:
    """Read all sheets from an OOXML .xlsx file into dicts keyed by header row."""
    sheets_data: dict[str, list[dict[str, str]]] = {}
    with zipfile.ZipFile(path, "r") as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall("main:si", OOXML_NS):
                parts = [t.text or "" for t in si.iter(f"{{{OOXML_NS['main']}}}t")]
                shared_strings.append("".join(parts))

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rel_map = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels_root}

        for sheet_elem in wb_root.findall(".//main:sheet", OOXML_NS):
            name = sheet_elem.attrib["name"]
            rid = sheet_elem.attrib[f"{{{OOXML_NS['r']}}}id"]
            target = rel_map[rid]
            if not target.startswith("xl/"):
                target = "xl/" + target.lstrip("/")

            raw_rows: list[list[str]] = []
            with zf.open(target) as sf:
                for _, elem in ET.iterparse(sf, events=("end",)):
                    if elem.tag == f"{{{OOXML_NS['main']}}}row":
                        row_map: dict[int, str] = {}
                        max_col = -1
                        for cell in elem.findall("main:c", OOXML_NS):
                            ref = cell.attrib.get("r", "")
                            col_idx = _parse_cell_ref(ref) if ref else (max_col + 1)
                            max_col = max(max_col, col_idx)
                            cell_type = cell.attrib.get("t")
                            v_elem = cell.find("main:v", OOXML_NS)
                            is_elem = cell.find("main:is", OOXML_NS)
                            val = ""
                            if cell_type == "s" and v_elem is not None and v_elem.text is not None:
                                val = shared_strings[int(v_elem.text)]
                            elif cell_type == "inlineStr" and is_elem is not None:
                                val = "".join(
                                    t.text or ""
                                    for t in is_elem.iter(f"{{{OOXML_NS['main']}}}t")
                                )
                            elif cell_type == "b" and v_elem is not None:
                                val = "TRUE" if v_elem.text == "1" else "FALSE"
                            elif v_elem is not None and v_elem.text is not None:
                                val = v_elem.text
                            row_map[col_idx] = val
                        if max_col >= 0:
                            raw_rows.append([row_map.get(i, "") for i in range(max_col + 1)])
                        elem.clear()

            if not raw_rows:
                sheets_data[name] = []
                continue
            headers = [h.strip() for h in raw_rows[0]]
            dict_rows: list[dict[str, str]] = []
            for row in raw_rows[1:]:
                padded = row + [""] * (len(headers) - len(row))
                if any(cell.strip() for cell in padded):
                    dict_rows.append(dict(zip(headers, padded)))
            sheets_data[name] = dict_rows
    return sheets_data


def _parse_int(val: str) -> int | None:
    if not val:
        return None
    try:
        return int(float(val))
    except ValueError:
        return None


def _parse_float(val: str) -> float | None:
    if not val:
        return None
    try:
        return float(val)
    except ValueError:
        return None


def _parse_bool(val: str) -> bool:
    return val.strip().upper() == "TRUE"


def _parse_csv_list(val: str) -> list[str]:
    if not val:
        return []
    seen: set[str] = set()
    items: list[str] = []
    for part in val.split(","):
        cleaned = part.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            items.append(cleaned)
    return items


def _normalize_certification(val: str) -> str:
    cleaned = " ".join(val.strip().split())
    if not cleaned:
        return "Unknown"
    if cleaned == "U/A":
        return "UA"
    return cleaned


def clean_record(
    raw: dict[str, str],
    where_to_watch_by_id: dict[str, list[dict[str, str]]] | None = None,
) -> dict[str, Any]:
    """Clean and normalize a single raw title record."""
    cleaned_raw = {k.strip(): (v.strip() if isinstance(v, str) else "") for k, v in raw.items() if k is not None}

    title_id = cleaned_raw["title_id"]
    record: dict[str, Any] = {
        "title_id": title_id,
        "type": cleaned_raw.get("type", ""),
        "title": cleaned_raw.get("title", ""),
        "original_title": cleaned_raw.get("original_title", ""),
        "language": cleaned_raw.get("language", ""),
        "industry": cleaned_raw.get("industry", ""),
        "era": cleaned_raw.get("era", ""),
        "length_bucket": cleaned_raw.get("length_bucket", "") or None,
        "status": cleaned_raw.get("status", "") or None,
        "certification_in": _normalize_certification(cleaned_raw.get("certification_in", "")),
        "intensity": cleaned_raw.get("intensity", ""),
        "hook": cleaned_raw.get("hook", ""),
        "overview": cleaned_raw.get("overview", ""),
        "watch_page_url": cleaned_raw.get("watch_page_url", "") or None,
        "poster_url": cleaned_raw.get("poster_url", "") or None,
        "tmdb_url": cleaned_raw.get("tmdb_url", "") or None,
        "imdb_url": cleaned_raw.get("imdb_url", "") or None,
        "search_text": cleaned_raw.get("search_text", ""),
        "data_as_of": cleaned_raw.get("data_as_of", ""),
    }

    for field in INT_FIELDS:
        record[field] = _parse_int(cleaned_raw.get(field, ""))

    for field in FLOAT_FIELDS:
        record[field] = _parse_float(cleaned_raw.get(field, ""))

    for field in BOOL_FIELDS:
        record[field] = _parse_bool(cleaned_raw.get(field, ""))

    for field in CSV_LIST_FIELDS:
        record[field] = _parse_csv_list(cleaned_raw.get(field, ""))

    # Join Where to watch if present; otherwise derive safe fallback from free_to_watch
    if where_to_watch_by_id and title_id in where_to_watch_by_id:
        offers = where_to_watch_by_id[title_id]
        record["where_to_watch"] = offers
        platforms = []
        seen_p: set[str] = set()
        for offer in offers:
            p = (offer.get("platform_group") or offer.get("provider_name") or "").strip()
            if p and p not in seen_p:
                seen_p.add(p)
                platforms.append(p)
        if platforms:
            record["streaming_in"] = platforms
        access_types = sorted(
            {(offer.get("access_type") or "").strip().lower() for offer in offers if offer.get("access_type")}
        )
        record["access_type"] = ", ".join(access_types) if access_types else "Not available"
    else:
        record["where_to_watch"] = []
        record["access_type"] = (
            "free"
            if record["free_to_watch"]
            else "Subscription / Paid (see TMDB watch page)"
        )

    return record


def load_and_clean_dataset(
    dataset_path: pathlib.Path = DEFAULT_DATASET_PATH,
    output_path: pathlib.Path = DEFAULT_OUTPUT_PATH,
    summary_path: pathlib.Path = DEFAULT_SUMMARY_PATH,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Load dataset (OOXML .xlsx or UTF-8 TSV), clean all rows, and save canonical JSON."""
    if not dataset_path.exists():
        raise FileNotFoundError(f"Dataset not found: {dataset_path}")

    where_to_watch_by_id: dict[str, list[dict[str, str]]] = {}
    if _is_ooxml_xlsx(dataset_path):
        file_format = "ooxml_xlsx"
        sheets = _read_ooxml_sheets(dataset_path)
        sheets_found = list(sheets.keys())
        titles_rows = sheets.get("Titles") or next(iter(sheets.values()), [])
        for offer in sheets.get("Where to watch", []):
            tid = (offer.get("title_id") or "").strip()
            if tid:
                where_to_watch_by_id.setdefault(tid, []).append(
                    {k: (v.strip() if isinstance(v, str) else "") for k, v in offer.items()}
                )
    else:
        file_format = "utf8_tsv"
        sheets_found = ["Titles (single TSV table)"]
        with open(dataset_path, "r", encoding="utf-8", newline="") as f:
            titles_rows = list(csv.DictReader(f, delimiter="\t"))

    canonical: dict[str, dict[str, Any]] = {}
    for raw_row in titles_rows:
        cleaned = clean_record(raw_row, where_to_watch_by_id or None)
        canonical[cleaned["title_id"]] = cleaned

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(canonical, f, ensure_ascii=False, indent=2)

    type_counts = Counter(r["type"] for r in canonical.values())
    lang_counts = Counter(r["language"] for r in canonical.values())
    cert_counts = Counter(r["certification_in"] for r in canonical.values())
    summary: dict[str, Any] = {
        "source_path": str(dataset_path),
        "detected_format": file_format,
        "sheets_found": sheets_found,
        "missing_sheets": (
            []
            if file_format == "ooxml_xlsx" and len(sheets_found) == 4
            else ["Where to watch", "Data dictionary", "Sources and credits"]
        ),
        "total_records": len(canonical),
        "type_counts": dict(type_counts),
        "language_counts": dict(lang_counts),
        "certification_counts": dict(cert_counts),
        "null_counts": {
            "runtime_min": sum(1 for r in canonical.values() if r["runtime_min"] is None),
            "rating": sum(1 for r in canonical.values() if r["rating"] is None),
            "binge_hours": sum(1 for r in canonical.values() if r["binge_hours"] is None),
            "poster_url": sum(1 for r in canonical.values() if r["poster_url"] is None),
            "imdb_url": sum(1 for r in canonical.values() if r["imdb_url"] is None),
        },
    }

    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    return canonical, summary


def main() -> None:
    load_dotenv()
    dataset_path = pathlib.Path(os.getenv("DATASET_PATH", str(DEFAULT_DATASET_PATH)))
    if not dataset_path.is_absolute():
        dataset_path = ROOT_DIR / dataset_path
    output_path = pathlib.Path(os.getenv("CANONICAL_DATA_PATH", str(DEFAULT_OUTPUT_PATH)))
    if not output_path.is_absolute():
        output_path = ROOT_DIR / output_path

    canonical, summary = load_and_clean_dataset(dataset_path, output_path, DEFAULT_SUMMARY_PATH)
    print(f"Detected format: {summary['detected_format']}")
    print(f"Sheets found: {summary['sheets_found']}")
    if summary["missing_sheets"]:
        print(f"Missing sheets: {summary['missing_sheets']}")
    print(f"Total cleaned records: {summary['total_records']}")
    print(f"Type counts: {summary['type_counts']}")
    print(f"Saved canonical JSON to: {output_path}")


if __name__ == "__main__":
    main()
