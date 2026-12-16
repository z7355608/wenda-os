"""Optional local OCR for image-only PDFs. No downloads, disk copy or cloud fallback."""
import os
from pathlib import Path
import shutil
import subprocess
import sys


MAX_BYTES = 4_000_000
TIMEOUT_SECONDS = 45
VISION = Path(__file__).with_suffix(".swift")


def extract_pdf(content: bytes) -> str:
    if not content or len(content) > MAX_BYTES or not content.startswith(b"%PDF-"):
        return ""
    if os.getenv("WENDA_LOCAL_OCR", "auto").lower() in {"0", "false", "off"}:
        return ""
    if sys.platform == "darwin" and Path("/usr/bin/swift").is_file() and (
            Path("/Library/Developer/CommandLineTools").is_dir() or Path("/Applications/Xcode.app").is_dir()):
        command = ["/usr/bin/swift", str(VISION)]
    elif shutil.which("tesseract"):
        # Isolate PDFium and the OCR engine in one bounded child.
        command = [sys.executable, "-B", str(Path(__file__).resolve())]
    else:
        return ""
    try:
        result = subprocess.run(command, input=content, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=TIMEOUT_SECONDS, check=True)
        return result.stdout.decode("utf-8").strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ""


def _tesseract(raw):
    import io
    import time
    import pypdfium2 as pdfium

    stop = time.monotonic() + TIMEOUT_SECONDS - 5
    binary = shutil.which("tesseract")
    if not binary:
        return ""
    opts = dict(stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
    langs = subprocess.run([binary, "--list-langs"], timeout=3, **opts).stdout.splitlines()
    selected = "+".join(name for name in ("chi_sim", "eng") if name.encode() in langs)
    if not selected:
        return ""
    pages = []
    with pdfium.PdfDocument(raw) as pdf:
        if not 1 <= len(pdf) <= 8:
            return ""
        for page in pdf:
            try:
                scale = min(3.0, 2400.0 / max(page.get_size()))
                image = page.render(scale=scale)
                try:
                    with io.BytesIO() as stream:
                        image.to_pil().save(stream, format="PNG")
                        result = subprocess.run([binary, "stdin", "stdout", "-l", selected],
                                                input=stream.getvalue(), timeout=max(.01, stop - time.monotonic()),
                                                **opts)
                finally:
                    image.close()
            finally:
                page.close()
            text = result.stdout.decode("utf-8").strip()
            if not text:
                return ""
            pages.append(text)
    return "\n".join(pages)


if __name__ == "__main__":
    data = sys.stdin.buffer.read(MAX_BYTES + 1)
    if len(data) <= MAX_BYTES:
        sys.stdout.buffer.write(_tesseract(data).encode("utf-8"))
