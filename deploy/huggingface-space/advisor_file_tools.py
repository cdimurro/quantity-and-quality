"""Document attachment extraction and per-turn downloadable file workspace."""

from __future__ import annotations

import base64
import csv
import io
import json
import mimetypes
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from advisor_pdf_vision import (
    MAX_AUTO_VISUAL_PAGES_PER_PDF,
    analyze_pdf_document,
    extract_pptx_visual_images,
    normalize_image_data_url,
    render_pdf_pages_for_tool,
)

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_PROMPT_EXTRACT_CHARS = 30_000
MAX_ARTIFACT_BYTES = 8 * 1024 * 1024

_TEXT_EXTS = {
    ".txt",
    ".md",
    ".markdown",
    ".csv",
    ".tsv",
    ".json",
    ".jsonl",
    ".yaml",
    ".yml",
    ".xml",
    ".html",
    ".htm",
    ".py",
    ".js",
    ".mjs",
    ".ts",
    ".tsx",
    ".css",
    ".sql",
    ".ini",
    ".cfg",
    ".toml",
    ".log",
    ".env",
    ".sh",
    ".ps1",
    ".svg",
    ".tex",
    ".rtf",
}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def sanitize_filename(name: str) -> str:
    base = Path(str(name or "file.txt").replace("\\", "/")).name.strip()
    cleaned = re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip(" .")
    return cleaned[:120] or "file.txt"


def _guess_mime(filename: str, fallback: str = "application/octet-stream") -> str:
    ext = Path(filename).suffix.lower()
    explicit = {
        ".md": "text/markdown; charset=utf-8",
        ".csv": "text/csv; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".pdf": "application/pdf",
        ".svg": "image/svg+xml",
    }
    if ext in explicit:
        return explicit[ext]
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or fallback


def _extract_pdf(raw: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    pages = []
    for idx, page in enumerate(reader.pages[:80], start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            pages.append(f"--- Page {idx} ---\n{txt}")
    return "\n\n".join(pages) or "(PDF contained no extractable text)"


def _extract_xlsx(raw: bytes) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    sections = []
    try:
        for sheet_name in wb.sheetnames[:15]:
            ws = wb[sheet_name]
            rows_out = []
            for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                if r_idx >= 300:
                    rows_out.append("... (truncated at 300 rows)")
                    break
                vals = ["" if v is None else str(v) for v in row]
                if any(v.strip() for v in vals):
                    rows_out.append(",".join(vals))
            if rows_out:
                sections.append(f"### Sheet: {sheet_name}\n" + "\n".join(rows_out))
    finally:
        wb.close()
    return "\n\n".join(sections) or "(Workbook was empty)"


def _extract_docx(raw: bytes) -> str:
    try:
        import docx

        doc = docx.Document(io.BytesIO(raw))
        parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for tbl in doc.tables:
            for row in tbl.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))
        return "\n".join(parts) or "(DOCX document was empty)"
    except ImportError:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        texts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
        return " ".join(texts) or "(DOCX document was empty)"


def _extract_pptx(raw: bytes) -> str:
    try:
        from pptx import Presentation

        prs = Presentation(io.BytesIO(raw))
        slides = []
        for idx, slide in enumerate(prs.slides[:60], start=1):
            bits = []
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    txt = (shape.text_frame.text or "").strip()
                    if txt:
                        bits.append(txt)
            if bits:
                slides.append(f"--- Slide {idx} ---\n" + "\n".join(bits))
        return "\n\n".join(slides) or "(Presentation had no text)"
    except ImportError:
        slides = []
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = sorted(
                n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")
            )
            for idx, name in enumerate(names[:60], start=1):
                root = ET.fromstring(zf.read(name))
                texts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
                if texts:
                    slides.append(f"--- Slide {idx} ---\n" + " ".join(texts))
        return "\n\n".join(slides) or "(Presentation had no text)"


def extract_attachment(
    att: dict[str, Any],
    *,
    render_visuals: bool = True,
    max_visual_pages: int = MAX_AUTO_VISUAL_PAGES_PER_PDF,
) -> dict[str, Any]:
    """Decode and extract text and visual page images from a user-uploaded attachment."""
    name = sanitize_filename(att.get("name") or "attachment.txt")
    ext = Path(name).suffix.lower()
    mime = (att.get("mime_type") or _guess_mime(name)).strip()

    if att.get("text") and not att.get("content_base64"):
        text = str(att["text"])
        raw = text.encode("utf-8", errors="replace")
        return {
            "name": name,
            "mime_type": mime,
            "size_bytes": len(raw),
            "kind": "text",
            "text": text,
            "image_data_url": None,
            "rendered_pages": [],
            "page_count": None,
            "raw_bytes": raw,
        }

    b64 = str(att.get("content_base64") or "").strip()
    if "," in b64 and b64.lower().startswith("data:"):
        b64 = b64.split(",", 1)[1]
    try:
        raw = base64.b64decode(b64, validate=False)
    except Exception as exc:
        return {
            "name": name,
            "mime_type": mime,
            "size_bytes": 0,
            "kind": "error",
            "text": f"Could not decode base64 for {name}: {exc}",
            "image_data_url": None,
            "rendered_pages": [],
            "page_count": None,
            "raw_bytes": None,
        }
    if len(raw) > MAX_FILE_BYTES:
        return {
            "name": name,
            "mime_type": mime,
            "size_bytes": len(raw),
            "kind": "error",
            "text": f"{name} exceeds the 10 MB upload limit.",
            "image_data_url": None,
            "rendered_pages": [],
            "page_count": None,
            "raw_bytes": None,
        }

    if ext in _IMAGE_EXTS or mime.startswith("image/"):
        img_mime = mime if mime.startswith("image/") else _guess_mime(name, "image/png")
        data_url, final_mime = normalize_image_data_url(raw, img_mime)
        return {
            "name": name,
            "mime_type": final_mime,
            "size_bytes": len(raw),
            "kind": "image",
            "text": f"[Uploaded image: {name}, {len(raw)} bytes, {final_mime}]",
            "image_data_url": data_url,
            "rendered_pages": [],
            "page_count": None,
            "raw_bytes": raw,
        }

    rendered_pages: list[dict[str, Any]] = []
    page_count: int | None = None
    try:
        if ext == ".pdf" or mime == "application/pdf":
            if render_visuals:
                pdf_info = analyze_pdf_document(
                    raw, filename=name, max_visual_pages=max_visual_pages
                )
                extracted = pdf_info["text"]
                rendered_pages = pdf_info["rendered_pages"]
                page_count = pdf_info["page_count"]
            else:
                extracted = _extract_pdf(raw)
                try:
                    from pypdf import PdfReader

                    page_count = len(PdfReader(io.BytesIO(raw)).pages)
                except Exception:
                    page_count = None
        elif ext in {".xlsx", ".xlsm"}:
            extracted = _extract_xlsx(raw)
        elif ext == ".docx":
            extracted = _extract_docx(raw)
        elif ext == ".pptx":
            extracted = _extract_pptx(raw)
            if render_visuals:
                rendered_pages = extract_pptx_visual_images(
                    raw, max_images=min(8, max_visual_pages)
                )
        elif ext in _TEXT_EXTS or mime.startswith("text/") or "json" in mime or "xml" in mime:
            extracted = raw.decode("utf-8", errors="replace")
        else:
            extracted = raw.decode("utf-8", errors="replace")
    except Exception as exc:
        extracted = f"(Could not parse {name} as {ext or mime}: {exc})"

    return {
        "name": name,
        "mime_type": mime,
        "size_bytes": len(raw),
        "kind": "document",
        "text": extracted,
        "image_data_url": None,
        "rendered_pages": rendered_pages,
        "page_count": page_count,
        "raw_bytes": raw,
    }


def _build_xlsx_bytes(content: str) -> bytes:
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="0D766F", end_color="0D766F", fill_type="solid")

    sheets: dict[str, list[list[Any]]] = {}
    stripped = content.strip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict) and isinstance(parsed.get("sheets"), dict):
                sheets = {str(k): v for k, v in parsed["sheets"].items() if isinstance(v, list)}
            elif isinstance(parsed, list) and parsed:
                if isinstance(parsed[0], dict):
                    cols = list(parsed[0].keys())
                    sheets = {"Data": [cols] + [[row.get(c, "") for c in cols] for row in parsed]}
                else:
                    sheets = {"Data": parsed}
        except json.JSONDecodeError:
            pass
    if not sheets:
        reader = csv.reader(io.StringIO(content))
        sheets = {"Sheet1": [row for row in reader]}

    first = True
    for sheet_name, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet(title=sheet_name[:31])
        ws.title = sheet_name[:31]
        first = False
        for r_idx, row in enumerate(rows, start=1):
            ws.append(list(row) if isinstance(row, (list, tuple)) else [row])
            if r_idx == 1:
                for cell in ws[1]:
                    cell.font = header_font
                    cell.fill = header_fill
        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=8)
            ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 3, 10), 48)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_docx_bytes(content: str) -> bytes:
    import docx

    doc = docx.Document()
    lines = content.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            i += 1
            continue
        if line.startswith("# "):
            doc.add_heading(line[2:].strip(), level=1)
        elif line.startswith("## "):
            doc.add_heading(line[3:].strip(), level=2)
        elif line.startswith("### "):
            doc.add_heading(line[4:].strip(), level=3)
        elif line.lstrip().startswith(("- ", "* ")):
            doc.add_paragraph(line.lstrip()[2:].strip(), style="List Bullet")
        elif "|" in line and i + 1 < len(lines) and re.match(r"^\s*\|?[\s:-]+\|", lines[i + 1]):
            headers = [c.strip() for c in line.strip().strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            table = doc.add_table(rows=1 + len(rows), cols=len(headers))
            for c_idx, h in enumerate(headers):
                table.rows[0].cells[c_idx].text = h
            for r_idx, row in enumerate(rows, start=1):
                for c_idx in range(min(len(headers), len(row))):
                    table.rows[r_idx].cells[c_idx].text = row[c_idx]
            continue
        else:
            doc.add_paragraph(line)
        i += 1
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _build_pdf_bytes(content: str) -> bytes:
    try:
        from fpdf import FPDF

        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()
        pdf.set_font("Helvetica", size=11)
        safe = content.encode("latin-1", errors="replace").decode("latin-1")
        for line in safe.splitlines():
            if line.startswith("# "):
                pdf.set_font("Helvetica", "B", 15)
                pdf.multi_cell(0, 8, line[2:].strip())
                pdf.set_font("Helvetica", size=11)
            elif line.startswith("## "):
                pdf.set_font("Helvetica", "B", 12)
                pdf.multi_cell(0, 7, line[3:].strip())
                pdf.set_font("Helvetica", size=11)
            else:
                pdf.multi_cell(0, 6, line if line.strip() else " ")
        return bytes(pdf.output())
    except ImportError:
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas

        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=letter)
        y = 750
        for line in content.splitlines():
            if y < 50:
                c.showPage()
                y = 750
            c.drawString(50, y, line[:105])
            y -= 15
        c.save()
        return buf.getvalue()


class TurnWorkspace:
    """Isolated per-request workspace for reading uploaded files and creating downloadable files."""

    def __init__(self, initial_files: list[dict[str, Any]] | None = None) -> None:
        self.files: dict[str, dict[str, Any]] = {}
        self.generated_artifacts: list[dict[str, Any]] = []
        for item in initial_files or []:
            self.add_uploaded(item, render_visuals=False)

    def add_uploaded(
        self,
        att: dict[str, Any],
        *,
        render_visuals: bool = True,
        max_visual_pages: int = MAX_AUTO_VISUAL_PAGES_PER_PDF,
    ) -> dict[str, Any]:
        extracted = extract_attachment(
            att, render_visuals=render_visuals, max_visual_pages=max_visual_pages
        )
        extracted["source"] = "uploaded"
        self.files[extracted["name"]] = extracted
        return extracted

    def inspect_pdf_pages(
        self,
        filename: str,
        pages: list[int],
        dpi: int = 200,
        crop: list[float] | None = None,
    ) -> dict[str, Any]:
        key = sanitize_filename(filename)
        entry = self.files.get(key) or self.files.get(filename)
        if not entry:
            return {
                "ok": False,
                "error": f"File '{filename}' not found. Available files: {list(self.files.keys())}",
            }
        raw = entry.get("raw_bytes")
        ext = Path(entry["name"]).suffix.lower()
        if not raw or (ext != ".pdf" and entry.get("mime_type") != "application/pdf"):
            return {
                "ok": False,
                "error": f"'{entry['name']}' is not a PDF with binary content available for visual page rendering.",
            }
        return render_pdf_pages_for_tool(
            raw, filename=entry["name"], pages=pages, dpi=dpi, crop=crop
        )

    def list_files(self) -> dict[str, Any]:
        items = [
            {
                "filename": f["name"],
                "source": f.get("source", "uploaded"),
                "mime_type": f["mime_type"],
                "size_bytes": f["size_bytes"],
                "preview": (f.get("text") or "")[:200],
            }
            for f in self.files.values()
        ]
        return {"ok": True, "count": len(items), "files": items}

    def read_file(
        self, filename: str, offset_chars: int = 0, max_chars: int = 24_000
    ) -> dict[str, Any]:
        key = sanitize_filename(filename)
        entry = self.files.get(key) or self.files.get(filename)
        if not entry:
            return {
                "ok": False,
                "error": f"File '{filename}' not found. Available files: {list(self.files.keys())}",
            }
        full = entry.get("text") or ""
        start = max(0, int(offset_chars or 0))
        cap = max(500, min(int(max_chars or 24_000), 40_000))
        chunk = full[start : start + cap]
        return {
            "ok": True,
            "filename": entry["name"],
            "total_chars": len(full),
            "offset_chars": start,
            "truncated": start + cap < len(full),
            "content": chunk,
        }

    def create_file(self, filename: str, content: str) -> dict[str, Any]:
        clean_name = sanitize_filename(filename)
        ext = Path(clean_name).suffix.lower()
        body = str(content or "")
        mime = _guess_mime(clean_name, "text/plain; charset=utf-8")

        try:
            if ext == ".xlsx":
                raw = _build_xlsx_bytes(body)
            elif ext == ".docx":
                raw = _build_docx_bytes(body)
            elif ext == ".pdf":
                raw = _build_pdf_bytes(body)
            else:
                raw = body.encode("utf-8")
        except Exception as exc:
            return {"ok": False, "error": f"Could not generate {clean_name}: {exc}"}

        if len(raw) > MAX_ARTIFACT_BYTES:
            return {
                "ok": False,
                "error": f"Generated file exceeds {MAX_ARTIFACT_BYTES} bytes limit.",
            }

        artifact = {
            "id": "art_" + uuid.uuid4().hex[:10],
            "filename": clean_name,
            "mime_type": mime,
            "size_bytes": len(raw),
            "content_base64": base64.b64encode(raw).decode("ascii"),
            "preview_text": body[:400],
        }
        self.files[clean_name] = {
            "name": clean_name,
            "mime_type": mime,
            "size_bytes": len(raw),
            "kind": "document",
            "source": "generated",
            "text": body,
            "image_data_url": None,
            "rendered_pages": [],
            "page_count": None,
            "raw_bytes": raw,
        }
        self.generated_artifacts.append(artifact)
        return {
            "ok": True,
            "filename": clean_name,
            "mime_type": mime,
            "size_bytes": len(raw),
            "download_url": f"artifact://{clean_name}",
            "_artifact": artifact,
        }

    def edit_file(
        self,
        filename: str,
        old_text: str | None = None,
        new_text: str | None = None,
        content: str | None = None,
    ) -> dict[str, Any]:
        clean_name = sanitize_filename(filename)
        entry = self.files.get(clean_name) or self.files.get(filename)
        if not entry:
            return {
                "ok": False,
                "error": f"Cannot edit '{filename}': file not found. Available files: {list(self.files.keys())}",
            }
        current = entry.get("text") or ""
        if content is not None:
            updated = str(content)
        elif old_text is not None and new_text is not None:
            if old_text not in current:
                return {
                    "ok": False,
                    "error": f"old_text was not found in '{clean_name}'. Call read_workspace_file first or supply full 'content'.",
                }
            updated = current.replace(old_text, str(new_text), 1)
        else:
            return {
                "ok": False,
                "error": "Provide either 'content' (full replacement) or both 'old_text' and 'new_text'.",
            }
        return self.create_file(clean_name, updated)

    def tool_definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "list_workspace_files",
                    "description": "List all files uploaded by the user or created/edited in this conversation.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "inspect_pdf_pages",
                    "description": (
                        "Render specific pages of an uploaded PDF visually at high resolution (up to 280 DPI), "
                        "optionally cropped to a normalized region [x0, y0, x1, y1] (0.0 to 1.0) to zoom in on "
                        "equipment nameplates, small tables, or engineering drawings."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "filename": {
                                "type": "string",
                                "description": "PDF filename in the workspace.",
                            },
                            "pages": {
                                "type": "array",
                                "items": {"type": "integer"},
                                "description": "1-based page numbers to render (max 6 per call).",
                            },
                            "dpi": {
                                "type": "integer",
                                "description": "Render resolution in DPI (72-280, default 200; use 240-280 for small nameplates).",
                            },
                            "crop": {
                                "type": "array",
                                "items": {"type": "number"},
                                "description": "Optional normalized crop box [x0, y0, x1, y1] in 0.0..1.0 to zoom onto a nameplate or table.",
                            },
                        },
                        "required": ["filename", "pages"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "read_workspace_file",
                    "description": "Read the full extracted text or table contents of an uploaded or generated file.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "filename": {
                                "type": "string",
                                "description": "Filename in the workspace.",
                            },
                            "offset_chars": {
                                "type": "integer",
                                "description": "Character offset (default 0).",
                            },
                            "max_chars": {
                                "type": "integer",
                                "description": "Max characters to read (default 24000).",
                            },
                        },
                        "required": ["filename"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "create_file",
                    "description": (
                        "Create a downloadable file for the user (.csv, .xlsx, .docx, .pdf, .md, .txt, .json, .html, .py, .svg). "
                        "For .xlsx pass CSV rows or JSON {sheets:{Sheet1:[[...]]}}. For .docx/.pdf pass clean Markdown/text. "
                        "Link to the file in your response using [Download filename](artifact://filename)."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "filename": {
                                "type": "string",
                                "description": "Output filename with extension (e.g. comparison.xlsx, report.md, analysis.csv).",
                            },
                            "content": {
                                "type": "string",
                                "description": "Full text, CSV, JSON, or Markdown content to write.",
                            },
                        },
                        "required": ["filename", "content"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "edit_file",
                    "description": (
                        "Edit an uploaded or previously created file and produce a new downloadable version. "
                        "Provide either old_text + new_text for a targeted edit, or full replacement content."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "filename": {
                                "type": "string",
                                "description": "Existing workspace filename to edit.",
                            },
                            "old_text": {
                                "type": "string",
                                "description": "Exact substring to replace.",
                            },
                            "new_text": {"type": "string", "description": "Replacement text."},
                            "content": {
                                "type": "string",
                                "description": "Full updated file content (alternative to old_text/new_text).",
                            },
                        },
                        "required": ["filename"],
                    },
                },
            },
        ]

    def execute_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any] | None:
        if name == "list_workspace_files":
            res = self.list_files()
        elif name == "inspect_pdf_pages":
            res = self.inspect_pdf_pages(
                args.get("filename", ""),
                pages=args.get("pages") or [],
                dpi=args.get("dpi", 200),
                crop=args.get("crop"),
            )
        elif name == "read_workspace_file":
            res = self.read_file(
                args.get("filename", ""), args.get("offset_chars", 0), args.get("max_chars", 24_000)
            )
        elif name == "create_file":
            res = self.create_file(args.get("filename", "output.txt"), args.get("content", ""))
        elif name == "edit_file":
            res = self.edit_file(
                args.get("filename", ""),
                old_text=args.get("old_text"),
                new_text=args.get("new_text"),
                content=args.get("content"),
            )
        else:
            return None

        artifact = res.pop("_artifact", None) if isinstance(res, dict) else None
        visual_parts = res.pop("_visual_parts", None) if isinstance(res, dict) else None
        ok = bool(isinstance(res, dict) and res.get("ok", True))
        if name in {"create_file", "edit_file"} and ok:
            summary = f"Saved {res['filename']} ({res['size_bytes']} B)"
        elif name == "inspect_pdf_pages" and ok:
            pages_str = ",".join(str(p) for p in res.get("pages_rendered", []))
            summary = f"Rendered {res['filename']} page(s) {pages_str} @ {res.get('dpi', 200)} DPI"
        elif name == "list_workspace_files":
            summary = f"{res.get('count', 0)} file(s) in workspace"
        elif name == "read_workspace_file" and ok:
            summary = f"Read {res['filename']} ({len(res.get('content', ''))} chars)"
        else:
            summary = str(res.get("error", f"Completed {name}"))[:120]
        return {
            "ok": ok,
            "layer": "standard",
            "layer_badge": "Files",
            "summary": summary,
            "result": res,
            "artifact": artifact,
            "visual_parts": visual_parts,
        }
