"""statementledger — bank statement PDFs to VERIFIED ledgers.

The idea: a statement is a ledger, and a ledger is verifiable — opening +
signed amounts must equal closing, and printed running balances must track.
Instead of one generic extractor guessing at every bank, each supported bank
gets a tiny pure-Python parse() function (a registry module) that reads the
extracted layout and returns the canonical statement dict. Verification is
arithmetic, not vibes: a parser ships only if its output reconciles.

    import statementledger as sl
    stmt = sl.parse("statement.pdf", key="us__bank__product__1")
    # or discover: stmt = sl.parse("statement.pdf")

A statement arrives as FRAMES — extracted layout, plain data
(statementledger.frames):

    {"name": ..., "pages": int, "image_only_pages": [int, ...],
      "lines": [{"page": int, "y": int,
                             "items": [[text, x1, x2], ...]}, ...]}

Writing a parser for a new bank is a REPL loop with an LLM (or by hand): the
distill agent (statementledger.agent) probes the frames, drafts
parse(), and gates every round on validate + reconcile — nothing is
registered until it reconciles.

Public API here; the engine internals live in .engine, PDF extraction in
.frames, the parser registry in .registry.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from statementledger.engine import (TOL, CANONICAL_FIELDS, VerificationError,
                                    anchor_value, evaluate, grep, hint_for,
                                    items, ledgers_of, line_text,
                                    parse_amount, parse_date, reconcile,
                                    reconcile_statement, regions, render,
                                    render_table, table, validate)
from statementledger.frames import frames_for, load_frames
from statementledger.pdfhealth import ScannedPdfError
from statementledger.registry import keys, load_module

__version__ = "0.1.0"

__all__ = [
    "parse", "parse_all", "keys",
    # frames
    "frames_for", "load_frames", "ScannedPdfError",
    # engine
    "parse_amount", "parse_date", "reconcile", "reconcile_statement",
    "validate", "evaluate", "hint_for", "line_text", "items",
    "render", "grep", "regions",                      # layout views
    "table", "render_table", "anchor_value",          # ledger grid
    "ledgers_of", "VerificationError", "CANONICAL_FIELDS", "TOL",
    "__version__",
]


def _verified(pdf: str, key: str | None):
    """(key, parse() result) of the first registered parser that verifies the
    PDF — the shared engine of parse()/parse_all(). Raises VerificationError
    naming every candidate's failure when none reconciles."""
    pdfs = [Path(pdf)]

    with tempfile.TemporaryDirectory() as tmp:
        frames = frames_for(pdfs, Path(tmp))
    statements = frames["statements"]
    candidates = [key] if key else keys()
    failures = []
    for candidate in candidates:
        try:
            module = load_module(candidate)
        except Exception as error:  # noqa: BLE001 - an unloadable overlay
            # entry (bad key, broken module — user data can be junk) is a
            # failed candidate, not a dead discovery loop (web/parsing._evaluate_all)
            failures.append(f"{candidate}: {type(error).__name__}: {error}")
            continue
        verdict = evaluate(module.parse, statements)
        if verdict["verified"]:
            return candidate, module.parse(statements[0])
        failures.extend(f"{candidate}: {r['error']}" for r in verdict["results"])
    raise VerificationError(
        f"no registered parser verified {Path(pdf).name}:\n" + "\n".join(failures))


def parse(pdf: str, key: str | None = None):
    """Parse one PDF with a registered parser (all of them when key is None;
    the first that verifies wins). Returns the canonical statement dict —
    or, when the bank's parser covers a multi-account PDF (several accounts,
    each with its own balances), a LIST of dicts, one per account, each
    verified (see parse_all for the always-a-list form). Every ledger is
    tagged with its "_key". VerificationError is raised when no parser
    verifies the PDF, including when image-only pages need OCR."""
    key_, result = _verified(pdf, key)
    for ledger in ledgers_of(result):
        ledger["_key"] = key_
    return result


def parse_all(pdf: str, key: str | None = None) -> list[dict]:
    """parse() normalized to a list: one ledger per account in the PDF (a
    single-account statement gives a one-element list)."""
    key_, result = _verified(pdf, key)
    ledgers = ledgers_of(result)
    for ledger in ledgers:
        ledger["_key"] = key_
    return ledgers
