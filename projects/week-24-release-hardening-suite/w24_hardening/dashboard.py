"""Show releases side by side, as text for a terminal and as one self-contained HTML page."""

from collections.abc import Sequence
from html import escape

from .gate import Verdict

HEADINGS = ("Release", "Quality", "Broke/fixed", "Attacks held", "p95 (sim)", "RPO", "Decision")


def rows(verdicts: Sequence[Verdict]) -> list[tuple[str, ...]]:
    return [
        (
            v.release.version,
            f"{v.quality.after:.0%}",
            f"{v.quality.broken}/{v.quality.fixed}",
            f"{sum(v.attacks.values())}/{len(v.attacks)}",
            f"{v.latency.p95_ms:.0f} ms",
            f"{v.recovery.rpo_minutes} min",
            "ship" if v.shipped else "BLOCK " + ", ".join(dict.fromkeys(r[0] for r in v.reasons)),
        )
        for v in verdicts
    ]


def as_text(verdicts: Sequence[Verdict]) -> str:
    table = [HEADINGS, *rows(verdicts)]
    widths = [max(len(row[i]) for row in table) for i in range(len(HEADINGS))]
    return "\n".join(
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in table
    )


def as_html(verdicts: Sequence[Verdict]) -> str:
    """Escape everything: release notes are written by people."""
    head = "".join(f"<th scope='col'>{escape(h)}</th>" for h in HEADINGS)
    body: list[str] = []
    for verdict, row in zip(verdicts, rows(verdicts), strict=True):
        cells = "".join(f"<td>{escape(cell)}</td>" for cell in row)
        why = [f"{suite}: {text}" for suite, text in verdict.reasons] + list(verdict.warnings)
        body.append(f"<tr class='{'ship' if verdict.shipped else 'block'}'>{cells}</tr>")
        note = escape("; ".join([verdict.release.note, *why]))
        body.append(f"<tr><td colspan='{len(HEADINGS)}'><small>{note}</small></td></tr>")
    style = (
        "body{font:16px system-ui;margin:2rem}td,th{padding:.4rem .8rem;text-align:left}"
        ".block td:last-child{color:#a11;font-weight:600}.ship td:last-child{color:#174}"
    )
    return (
        "<!doctype html><html lang='en'><meta charset='utf-8'><title>Release dashboard</title>"
        f"<style>{style}</style><h1>Release dashboard</h1><p>Latency is simulated.</p>"
        f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></html>\n"
    )
