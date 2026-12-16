import re
from typing import Optional


class DocumentParser:
    """Simple parser boundary for phase-1 file types."""

    def parse_bytes(self, filename: str, content: bytes, content_type: Optional[str] = None) -> str:
        suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else "txt"
        if suffix in ("txt", "md"):
            return content.decode("utf-8", errors="ignore")
        if suffix == "html":
            text = content.decode("utf-8", errors="ignore")
            try:
                from bs4 import BeautifulSoup

                return BeautifulSoup(text, "html.parser").get_text("\n")
            except Exception:
                return re.sub(r"<[^>]+>", " ", text)
        if suffix == "pdf":
            return self._parse_pdf(content)
        if suffix == "docx":
            return self._parse_docx(content)
        return content.decode("utf-8", errors="ignore")

    def _parse_pdf(self, content: bytes) -> str:
        try:
            import io
            import pdfplumber

            with pdfplumber.open(io.BytesIO(content)) as pdf:
                text = "\n".join(page.extract_text() or "" for page in pdf.pages)
            if text.strip():
                return text
            from backend.app.knowledge.local_ocr import extract_pdf
            return extract_pdf(content)
        except Exception:
            return ""

    def _parse_docx(self, content: bytes) -> str:
        try:
            import io
            import docx

            document = docx.Document(io.BytesIO(content))
            # Preserve body order. Each table row remains a single addressable line.
            from docx.table import Table
            from docx.text.paragraph import Paragraph
            from docx.oxml.ns import qn
            lines = []
            for child in document.element.body.iterchildren():
                if child.tag == qn("w:p"):
                    lines.append(Paragraph(child, document).text)
                elif child.tag == qn("w:tbl"):
                    for row in Table(child, document).rows:
                        lines.append(" | ".join(" ".join(c.text.split()) for c in row.cells))
            return "\n".join(lines)
        except Exception:
            return ""
