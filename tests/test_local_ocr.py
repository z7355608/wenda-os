"""Generated test pages only. No document files, model server or cloud credentials."""
import io
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont
import pdfplumber
import pytest

from backend.app.knowledge import local_ocr as ocr
from backend.app.knowledge.parser import DocumentParser


def scan(count=1, font=None):
    # Synthesize a page rather than including a scan or a font in the repository.
    with Image.new("RGB", (1050, 330), "white") as page:
        if font:
            ImageDraw.Draw(page).text((38, 90), "青禾项目  WENDA  5837",
                                     font=ImageFont.truetype(str(font), 70), fill="black")
        with io.BytesIO() as raw:
            page.save(raw, format="PDF", resolution=160, save_all=True, append_images=[page] * (count - 1))
            return raw.getvalue()


def test_real_parser_invokes_local_ocr_only_on_image_only_documents(monkeypatch):
    calls = []
    monkeypatch.setattr(ocr, "extract_pdf", lambda raw: calls.append(raw) or "本机识别")
    raw = scan()
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        assert not any(p.extract_text() for p in pdf.pages)
    parser = DocumentParser()
    assert parser.parse_bytes("scan.pdf", raw).strip() == "本机识别"
    monkeypatch.setattr(pdfplumber.page.Page, "extract_text", lambda page: "原有文字")
    assert parser.parse_bytes("searchable.pdf", raw) == "原有文字"
    assert calls == [raw]


def test_no_downloads_or_unbounded_requests(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected OCR invocation")
    monkeypatch.setattr(ocr.subprocess, "run", forbidden)
    monkeypatch.setenv("WENDA_LOCAL_OCR", "off")
    assert ocr.extract_pdf(scan()) == ""
    monkeypatch.delenv("WENDA_LOCAL_OCR")
    assert ocr.extract_pdf(b"%PDF-" + b"0" * ocr.MAX_BYTES) == ""
    assert ocr.extract_pdf(b"unrelated") == ""
    monkeypatch.setattr(ocr.sys, "platform", "linux")
    monkeypatch.setattr(ocr.shutil, "which", lambda _: None)
    assert ocr.extract_pdf(scan()) == ""


def test_timeout_returns_no_partial_text(monkeypatch):
    raw = scan()
    monkeypatch.delenv("WENDA_LOCAL_OCR", raising=False)
    monkeypatch.setattr(ocr.sys, "platform", "linux")
    monkeypatch.setattr(ocr.shutil, "which", lambda _: "tesseract")

    def expired(command, **kwargs):
        assert kwargs["input"] is raw
        assert kwargs["timeout"] == 45 and kwargs["check"] is True
        raise subprocess.TimeoutExpired(command, 45, output=b"partial")
    monkeypatch.setattr(ocr.subprocess, "run", expired)
    assert ocr.extract_pdf(raw) == ""


def test_pdfium_renders_only_bounded_pages_for_tesseract(monkeypatch):
    calls = []
    monkeypatch.setattr(ocr.shutil, "which", lambda _: "tesseract")

    def simulate_engine(command, **kwargs):
        if "--list-langs" in command:
            return subprocess.CompletedProcess(command, 0, stdout=b"eng\nchi_sim\n")
        assert command == ["tesseract", "stdin", "stdout", "-l", "chi_sim+eng"]
        with Image.open(io.BytesIO(kwargs["input"])) as page:
            assert max(page.size) <= 2400
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=b"simulated")
    monkeypatch.setattr(ocr.subprocess, "run", simulate_engine)
    assert ocr._tesseract(scan(9)) == ""
    assert not calls
    assert ocr._tesseract(scan(2)) == "simulated\nsimulated"
    assert len(calls) == 2


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS Vision only")
def test_vision_real_synthetic_scan(monkeypatch):
    font = Path("/System/Library/Fonts/Supplemental/Songti.ttc")
    if not font.is_file() or not Path("/usr/bin/swift").is_file() or not (
            Path("/Library/Developer/CommandLineTools").is_dir() or Path("/Applications/Xcode.app").is_dir()):
        pytest.skip("requires local Swift and Songti")
    monkeypatch.delenv("WENDA_LOCAL_OCR", raising=False)
    assert ocr.extract_pdf(scan(9, font)) == ""
    result = ocr.extract_pdf(scan(1, font)).replace(" ", "")
    assert "青禾项目" in result and "5837" in result
