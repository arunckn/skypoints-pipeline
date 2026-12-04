"""Source adapters: turn each inbound file into canonical raw rows, streaming.

Adapters never reject data. A structurally broken line becomes a row with `parse_error` set so it is
counted, kept in raw for audit, and surfaced in staging as MALFORMED_ROW. Adapters are stateless and
per-file, so billions of rows scale out by running one adapter per file/part in parallel and
bulk-loading the output (COPY / COPY INTO) rather than inserting row by row.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from .config import CANONICAL_FIELDS, Source


@dataclass
class ParsedFile:
    """Rows are produced lazily; `notes` is filled in as the iterator is consumed (header issues first)."""
    rows: Iterator[dict[str, Any]]
    notes: list[tuple[str, str, str]] = field(default_factory=list)   # (check_name, severity, detail)


def stringify(value: Any) -> str | None:
    """Spreadsheet/CSV cell -> text without changing meaning (20121013.0 -> '20121013')."""
    if value is None:
        return None
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.strftime("%Y%m%d")
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    s = str(value).strip()
    if re.fullmatch(r"-?\d+\.0+", s):
        s = s.split(".")[0]
    return s or None


def _empty_row(line_no: int) -> dict[str, Any]:
    row: dict[str, Any] = {"line_no": line_no, "record_type": "D", "parse_error": None}
    row.update({f: None for f in CANONICAL_FIELDS})
    return row


def _check_header(source: Source, header: list[str]) -> list[tuple[str, str, str]]:
    notes: list[tuple[str, str, str]] = []
    present = set(header)
    missing_required = [c for c in source.required_header_columns if c not in present]
    if missing_required:
        raise ValueError(f"{source.name}: required header column(s) missing: {missing_required}")
    missing_expected = [c for c in source.expected_header_columns if c not in present]
    if missing_expected:
        notes.append(("HEADER_MISSING_COLUMN", "WARN",
                      f"header lacks documented column(s): {', '.join(missing_expected)}"))
    unknown = [c for c in header if c and c not in source.columns]
    if unknown:
        notes.append(("HEADER_UNKNOWN_COLUMN", "WARN",
                      f"header has unmapped column(s) that were ignored: {', '.join(unknown)}"))
    dupes = sorted({c for c in header if header.count(c) > 1})
    if dupes:
        raise ValueError(f"{source.name}: duplicate header column(s): {dupes}")
    return notes


def _apply_defaults(source: Source, row: dict[str, Any]) -> None:
    if source.default_country and not row.get("country"):
        row["country"] = source.default_country


def read_pipe(source: Source, path: Path) -> ParsedFile:
    """`|H|a|b|...` header then `|D|v1|v2|...` details. Header-driven, so a column the spec lists but the
    file omits (the sample has no Post_Code) cannot shift every later field."""
    fh = open(path, encoding="utf-8-sig", newline="")
    first = fh.readline()
    header_tokens = first.rstrip("\r\n").split("|")
    if len(header_tokens) < 3 or header_tokens[0] != "" or header_tokens[1] != "H":
        fh.close()
        raise ValueError(f"{path.name}: first line is not a '|H|...' header record")
    header = [h.strip() for h in header_tokens[2:]]
    if header and header[-1] == "":              # tolerate a trailing delimiter
        header.pop()
    parsed = ParsedFile(rows=iter(()))
    parsed.notes.extend(_check_header(source, header))
    mapping = [source.columns.get(h) for h in header]

    def gen() -> Iterator[dict[str, Any]]:
        with fh:
            for line_no, line in enumerate(fh, start=2):
                line = line.rstrip("\r\n")
                if not line.strip():
                    continue
                tokens = line.split("|")
                row = _empty_row(line_no)
                if len(tokens) < 3 or tokens[0] != "" or tokens[1] not in ("D", "H", "T"):
                    row["parse_error"] = "unrecognised record layout"
                    row["member_name"] = line[:255]
                    yield row
                    continue
                row["record_type"] = tokens[1]
                if row["record_type"] != "D":
                    continue                       # repeated header / trailer records carry no member
                values = tokens[2:]
                if values and values[-1] == "" and len(values) == len(header) + 1:
                    values = values[:-1]
                if len(values) != len(header):
                    row["parse_error"] = f"expected {len(header)} fields, got {len(values)}"
                    row["member_name"] = values[0] if values else None
                    row["member_id"] = values[1] if len(values) > 1 else None
                    yield row
                    continue
                for target, value in zip(mapping, values):
                    if target:
                        row[target] = stringify(value)
                _apply_defaults(source, row)
                yield row

    parsed.rows = gen()
    return parsed


def read_csv(source: Source, path: Path) -> ParsedFile:
    fh = open(path, encoding="utf-8-sig", newline="")
    reader = csv.reader(fh)
    try:
        header = [h.strip() for h in next(reader)]
    except StopIteration:
        fh.close()
        raise ValueError(f"{path.name}: empty file")
    parsed = ParsedFile(rows=iter(()))
    parsed.notes.extend(_check_header(source, header))
    mapping = [source.columns.get(h) for h in header]

    def gen() -> Iterator[dict[str, Any]]:
        with fh:
            for line_no, values in enumerate(reader, start=2):
                if not any(v.strip() for v in values):
                    continue
                row = _empty_row(line_no)
                if len(values) != len(header):
                    row["parse_error"] = f"expected {len(header)} fields, got {len(values)}"
                    yield row
                    continue
                for target, value in zip(mapping, values):
                    if target:
                        row[target] = stringify(value)
                _apply_defaults(source, row)
                yield row

    parsed.rows = gen()
    return parsed


def read_xlsx(source: Source, path: Path) -> ParsedFile:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    try:
        header = [stringify(h) or "" for h in next(it)]
    except StopIteration:
        raise ValueError(f"{path.name}: empty workbook")
    parsed = ParsedFile(rows=iter(()))
    parsed.notes.extend(_check_header(source, header))
    mapping = [source.columns.get(h) for h in header]

    def gen() -> Iterator[dict[str, Any]]:
        try:
            for line_no, values in enumerate(it, start=2):
                if not any(v not in (None, "") for v in values):
                    continue
                row = _empty_row(line_no)
                for target, value in zip(mapping, values):
                    if target:
                        row[target] = stringify(value)
                _apply_defaults(source, row)
                yield row
        finally:
            wb.close()

    parsed.rows = gen()
    return parsed


READERS = {"pipe": read_pipe, "csv": read_csv, "xlsx": read_xlsx}


def read_members(source: Source, path: Path) -> ParsedFile:
    try:
        return READERS[source.type](source, Path(path))
    except KeyError:
        raise ValueError(f"unknown source type {source.type!r} for {source.name}")


def feed_date_from_name(path: Path, regex: str) -> dt.date | None:
    m = re.search(regex, Path(path).name)
    if not m:
        return None
    try:
        return dt.datetime.strptime(m.group(1), "%Y%m%d").date()
    except ValueError:
        return None


def read_redemption_documents(path: Path) -> Iterator[tuple[int, str]]:
    """Yield (line_no, json_text) per member document. Accepts NDJSON, a single JSON object, or a JSON array.
    A line that is not valid JSON is yielded as-is (None payload handling is the loader's job)."""
    path = Path(path)
    with open(path, encoding="utf-8-sig") as fh:
        head = fh.read(1)
        fh.seek(0)
        if head == "[":                                   # whole-file array
            for i, doc in enumerate(json.load(fh), start=1):
                yield i, json.dumps(doc, separators=(",", ":"))
            return
        text_lines = fh.read().splitlines()
    # Either NDJSON (one doc per line) or one pretty-printed object spread over many lines.
    try:
        whole = json.loads("\n".join(text_lines))
        yield 1, json.dumps(whole, separators=(",", ":"))
        return
    except json.JSONDecodeError:
        pass
    for i, line in enumerate(text_lines, start=1):
        if line.strip():
            yield i, line
