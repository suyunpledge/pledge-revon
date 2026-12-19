"""The grid, selection statistics, formulas and native charts must agree on text identifiers."""
import math
import re


def numeric(raw):
    text = raw.strip()
    if not re.fullmatch(r"[+-]?(?:(?:0|[1-9][0-9]{0,14})(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?", text):
        return None
    value = float(text)
    return value if math.isfinite(value) else None
