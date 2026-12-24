"""Read numeric observations from a reviewed, line-oriented PDF table.

An owner first checks the row-major extraction against the rendered table,
including column headings, caption, units, row order and missing markers.
Bind the layout to the exact approved fragment. A question may select facts
but cannot supply or override their scope. No OCR or model-generated values.
"""
from dataclasses import dataclass
import re

from agent_knowledge.search.decision import Evidence
from agent_knowledge.storage.safeio import canonical, digest


def _label(x):
    return type(x) is str and 0 < len(x) <= 500 and x.strip() == x and x.isprintable()


@dataclass(frozen=True)
class TableLayout:
    stamp: str
    caption_lines: int
    headings: tuple[str, ...]
    rows: tuple[str, ...]
    fact: str
    unit: str
    scope: tuple[tuple[str, str], ...]
    columns: tuple[str, ...]


def fingerprint(item):
    if type(item) is not Evidence or not all(_label(k) for k in (
            item.source, item.revision, item.fragment)):
        raise ValueError("invalid_reference")
    if type(item.text) is not str or not 0 < len(item.text) <= 4096:
        raise ValueError("invalid_excerpt")
    return digest(canonical(vars(item)))


def _distinct(labels):
    return (type(labels) is tuple and 0 < len(labels) <= 100
            and all(_label(x) for x in labels) and len(labels) == len(set(labels)))


def observations(item, layout):
    """Emit every measured cell. Keep a missing cell as a hint without a value.

    The first column identifies subjects. Additional columns may be present
    but only reviewed numeric columns are projected. Labels are exact strings.
    """
    if type(layout) is not TableLayout or layout.stamp != fingerprint(item):
        raise ValueError("stale_table")
    if (type(layout.caption_lines) is not int or not 0 <= layout.caption_lines <= 100
            or not _distinct(layout.headings) or not _distinct(layout.rows)
            or not _distinct(layout.columns) or not set(layout.columns) <= set(layout.headings[1:])
            or not _label(layout.fact) or not _label(layout.unit)):
        raise ValueError("invalid_layout")
    if (type(layout.scope) is not tuple or not layout.scope
            or not all(type(pair) is tuple and len(pair) == 2 and all(map(_label, pair))
                       for pair in layout.scope)):
        raise ValueError("invalid_scope")
    scope = dict(layout.scope)
    if len(scope) != len(layout.scope) or {"column", "unit"} & scope.keys():
        raise ValueError("invalid_scope")
    lines = item.text.splitlines()[layout.caption_lines:]
    width = len(layout.headings)
    if len(lines) != width * (1 + len(layout.rows)) or tuple(lines[:width]) != layout.headings:
        raise ValueError("misaligned_table")
    output = []
    for i, subject in enumerate(layout.rows, 1):
        block = lines[i * width:(i + 1) * width]
        if block[0] != subject:
            raise ValueError("misaligned_table")
        for heading in layout.columns:
            value = block[layout.headings.index(heading)]
            row = dict(subject=subject, fact=layout.fact, source_id=item.source,
                       evidence_id=item.fragment, excerpt_stamp=layout.stamp,
                       conditions=dict(scope, column=heading, unit=layout.unit))
            if value in ("–", "—", "-", "N/A"):
                row["kind"] = "hint"
            elif re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", value):
                row.update(kind="direct", value=value)
            else:
                raise ValueError("invalid_cell")
            output.append(row)
    return output
