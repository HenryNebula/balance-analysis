"""Image-only pages must survive framing, prompting and verification."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

import statementledger as sl
from statementledger import agent
from web import parsing
from web.agent_events import TraceDeriver


SUMMARY = (
    "Opening balance 500.00",
    "Deposits and other additions 60.00",
    "Withdrawals and other subtractions 60.00",
    "Closing balance 500.00",
)
TRANSACTIONS = (
    "2026-01-02 Seed sale +60.00",
    "2026-01-03 Workshop rental -30.00",
    "2026-01-04 Plant supplies -20.00",
    "2026-01-05 Packing materials -10.00",
)


def make_statement(path: Path, *pages: str) -> Path:
    pdf = canvas.Canvas(str(path), pagesize=(612, 792), invariant=1)
    for page in pages:
        if page in {"summary", "transactions", "decorated"}:
            text = TRANSACTIONS if page == "transactions" else SUMMARY
            for index, row in enumerate(text):
                pdf.drawString(50, 720 - 24 * index, row)
        if page == "image":
            image = Image.new("RGB", (612, 792), "white")
            drawing = ImageDraw.Draw(image)
            for index, row in enumerate(TRANSACTIONS):
                drawing.text((50, 72 + 24 * index), row, fill="black")
            pdf.drawImage(ImageReader(image), 0, 0, 612, 792)
        if page == "decorated":
            logo = Image.new("RGB", (32, 32), "navy")
            pdf.drawImage(ImageReader(logo), 500, 720)
        pdf.showPage()
    pdf.save()
    return path


def summary_as_transactions(frames):
    """Deliberately bad but reconciling. It reads the printed summary only."""
    amounts = {}
    for line in frames["lines"]:
        label, amount = sl.line_text(line).rsplit(" ", 1)
        amounts[label] = float(amount)
    return {
        "bank_name": "Imaginary Cooperative",
        "account_number": "fictional-checking",
        "opening_balance": amounts["Opening balance"],
        "closing_balance": amounts["Closing balance"],
        "transactions": [
            {"description": "Deposits and other additions", "date": None,
             "amount": amounts["Deposits and other additions"]},
            {"description": "Withdrawals and other subtractions", "date": None,
             "amount": -amounts["Withdrawals and other subtractions"]},
        ],
    }


def test_balanced_summary_cannot_verify_mixed_statement(tmp_path):
    pdf = make_statement(tmp_path / "mixed.pdf", "summary", "image")
    frames = sl.frames_for([pdf], tmp_path)["statements"][0]
    assert {line["page"] for line in frames["lines"]} == {0}
    assert sl.reconcile_statement(summary_as_transactions(frames)) is None

    verdict = sl.evaluate(summary_as_transactions, [frames])
    assert verdict["verified"] is False
    result = verdict["results"][0]
    assert result["rows"] == 2
    assert "page 2" in result["error"]
    assert "OCR" in result["error"]
    assert result["coverage"] == {"pages": 2, "image_only_pages": [1]}
    assert "page 2" in result["warnings"][0]
    assert frames["pages"] == 2
    assert frames["image_only_pages"] == [1]


def test_mixed_statement_prompt_and_trace_use_actual_page_count(tmp_path):
    pdf = make_statement(tmp_path / "mixed.pdf", "summary", "image")
    messages = []

    def fake_chat(prompt, _tools, temperature=0.0):
        messages.extend(prompt)
        return {"content": "Capture prompt only."}

    trace = agent.Trace(tmp_path)
    try:
        _artifact, verified, _history = agent.agent_loop(
            [pdf], tmp_path, 1, trace, chat=fake_chat,
        )
    finally:
        trace.close()
    assert not verified
    prompt = messages[1]["content"]
    assert "(2 pages, 4 lines)" in prompt
    assert "page 2" in prompt
    assert "extractable text" in prompt
    events = [json.loads(line) for line in trace.events_path.read_text().splitlines()]
    observed = next(event for event in events if event["type"] == "frames")
    assert observed["pages"] == 2
    assert observed["image_only_pages"] == [1]
    deriver = TraceDeriver()
    replayed = deriver.feed(trace.path.read_text()) + deriver.close()
    replayed_frames = next(event for event in replayed if event["type"] == "frames")
    assert replayed_frames["pages"] == 2
    assert replayed_frames["image_only_pages"] == [1]


def test_registered_probe_reports_the_mixed_page_blocker(tmp_path, monkeypatch):
    pdf = make_statement(tmp_path / "mixed.pdf", "summary", "image")
    parser = SimpleNamespace(parse=summary_as_transactions)
    monkeypatch.setattr(sl, "load_module", lambda _key, _overlay: parser)
    result = parsing.probe(pdf, ["fixture"], overlay=tmp_path)
    assert not result["ok"]
    assert result["verified_keys"] == []
    assert result["stmt"] is None
    assert "page 2" in result["attempts"][0]["error"]


@pytest.mark.parametrize(("pages", "text_pages"), [
    (("summary", "transactions"), {0, 1}),
    (("summary", "blank"), {0}),
    (("decorated",), {0}),
    (("blank",), set()),
])
def test_frames_count_digital_blank_and_decorated_pages(tmp_path, pages, text_pages):
    pdf = make_statement(tmp_path / "control.pdf", *pages)
    frames = sl.frames_for([pdf], tmp_path)["statements"][0]
    assert frames["pages"] == len(pages)
    assert {line["page"] for line in frames["lines"]} == text_pages
    assert frames["image_only_pages"] == []


def test_fully_scanned_still_requires_ocr(tmp_path):
    pdf = make_statement(tmp_path / "scan.pdf", "image")
    with pytest.raises(sl.ScannedPdfError, match="OCR"):
        sl.frames_for([pdf], tmp_path)
