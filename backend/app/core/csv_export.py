"""Spreadsheet-safe textual cells; numeric accounting values remain numbers."""


def safe_cell(value):
    if isinstance(value, str) and (value[:1] in ("\t", "\r", "\n") or value.lstrip().startswith(("=", "+", "-", "@"))):
        return "'" + value
    return value
