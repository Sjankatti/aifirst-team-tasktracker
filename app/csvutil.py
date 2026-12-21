"""CSV helpers. Cells that start with = + - @ (or tab / carriage return) are run as formulas by Excel and
Google Sheets, so a task title like '=HYPERLINK(...)' could execute when a manager opens an export.
Such text cells get a leading apostrophe, which spreadsheets show as plain text. Numbers are left alone."""
from __future__ import annotations

FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(v):
    if isinstance(v, str) and v.startswith(FORMULA_START):
        return "'" + v
    return v


def safe_row(row) -> list:
    return [safe_cell(v) for v in row]
