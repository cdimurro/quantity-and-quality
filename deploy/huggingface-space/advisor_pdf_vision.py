"""Visual rendering for scanned PDFs, image slide decks, and high-DPI page inspection."""

from __future__ import annotations

import base64
import io
from typing import Any

MAX_AUTO_VISUAL_PAGES_PER_PDF = 16
MAX_INSPECT_PAGES_PER_CALL = 6
MIN_INSPECT_DPI = 72
MAX_INSPECT_DPI = 280


def normalize_image_data_url(
    raw: bytes,
    mime: str = "image/png",
    *,
    max_dim: int = 1800,
    jpeg_quality: int = 86,
) -> tuple[str, str]:
    """Resize/compress oversized uploaded images into compact data URLs for multimodal LLMs."""
    try:
        from PIL import Image, ImageOps

        Image.MAX_IMAGE_PIXELS = 40_000_000
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im)
            w, h = im.size
            needs_resize = max(w, h) > max_dim
            needs_compress = len(raw) > 1_200_000
            if not needs_resize and not needs_compress and mime.startswith("image/"):
                b64 = base64.b64encode(raw).decode("ascii")
                return f"data:{mime};base64,{b64}", mime

            if needs_resize:
                im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
            out = io.BytesIO()
            if has_alpha:
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").split()[-1])
                bg.save(out, format="JPEG", quality=jpeg_quality, optimize=True)
            else:
                im.convert("RGB").save(out, format="JPEG", quality=jpeg_quality, optimize=True)
            encoded = base64.b64encode(out.getvalue()).decode("ascii")
            return f"data:image/jpeg;base64,{encoded}", "image/jpeg"
    except Exception:
        safe_mime = mime if mime.startswith("image/") else "image/png"
        b64 = base64.b64encode(raw).decode("ascii")
        return f"data:{safe_mime};base64,{b64}", safe_mime


def _encode_pil_jpeg(img: Any, *, max_dim: int, quality: int = 84) -> tuple[str, int, int]:
    from PIL import Image

    rgb = img.convert("RGB")
    if max(rgb.size) > max_dim:
        rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=quality, optimize=True)
    w, h = rgb.size
    rgb.close()
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}", w, h


def _render_pdfium_pages(
    raw: bytes,
    page_numbers: list[int],
    *,
    dpi: int,
    max_dim: int,
    quality: int = 84,
    crop: list[float] | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    import pypdfium2 as pdfium

    rendered: list[dict[str, Any]] = []
    doc = pdfium.PdfDocument(raw)
    try:
        total = len(doc)
        scale = max(MIN_INSPECT_DPI, min(dpi, MAX_INSPECT_DPI)) / 72.0
        for pno in page_numbers:
            if pno < 1 or pno > total:
                continue
            page = doc[pno - 1]
            bitmap = None
            pil_img = None
            try:
                bitmap = page.render(scale=scale)
                pil_img = bitmap.to_pil()
                if crop and len(crop) == 4:
                    x0, y0, x1, y1 = [max(0.0, min(1.0, float(v))) for v in crop]
                    if x1 > x0 + 0.02 and y1 > y0 + 0.02:
                        pw, ph = pil_img.size
                        box = (int(x0 * pw), int(y0 * ph), int(x1 * pw), int(y1 * ph))
                        cropped = pil_img.crop(box)
                        pil_img.close()
                        pil_img = cropped
                data_url, w, h = _encode_pil_jpeg(pil_img, max_dim=max_dim, quality=quality)
                rendered.append(
                    {
                        "page": pno,
                        "label": f"Page {pno} of {total}",
                        "data_url": data_url,
                        "width": w,
                        "height": h,
                    }
                )
            finally:
                if pil_img is not None:
                    pil_img.close()
                if bitmap is not None:
                    bitmap.close()
                page.close()
        return total, rendered
    finally:
        doc.close()


def analyze_pdf_document(
    raw: bytes,
    *,
    filename: str = "document.pdf",
    max_visual_pages: int = MAX_AUTO_VISUAL_PAGES_PER_PDF,
) -> dict[str, Any]:
    """Extract text from PDF pages and render scanned/image-heavy pages to visual JPEG images."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    total_pages = len(reader.pages)
    text_sections: list[str] = []
    visual_candidates: list[int] = []
    text_page_count = 0

    for idx, page in enumerate(reader.pages[:120], start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            text_page_count += 1
            text_sections.append(f"--- Page {idx} ---\n{txt}")

        has_images = False
        try:
            has_images = len(page.images) > 0
        except Exception:
            has_images = False

        # Scanned pages, image slides, or sparse-text pages with photos/charts/nameplates
        if len(txt) < 120 or (has_images and len(txt) < 350):
            visual_candidates.append(idx)

    selected_pages = visual_candidates[:max_visual_pages]
    remaining_visual = visual_candidates[max_visual_pages:]

    rendered_pages: list[dict[str, Any]] = []
    render_error: str | None = None
    if selected_pages:
        count = len(selected_pages)
        if count <= 6:
            dpi, max_dim = 165, 1500
        elif count <= 12:
            dpi, max_dim = 140, 1280
        else:
            dpi, max_dim = 115, 1080
        try:
            total_pages, rendered_pages = _render_pdfium_pages(
                raw, selected_pages, dpi=dpi, max_dim=max_dim, quality=84
            )
        except Exception as exc:
            render_error = str(exc)

    header_bits = [
        f"[PDF: {filename} | {total_pages} page(s)",
        f"{text_page_count} with extractable text",
        f"{len(rendered_pages)} rendered visually as images]",
    ]
    notes: list[str] = ["; ".join(header_bits)]
    if rendered_pages:
        p_list = ", ".join(str(p["page"]) for p in rendered_pages)
        notes.append(
            f"Visual images attached for page(s): {p_list}. "
            "Use inspect_pdf_pages to view other pages or zoom in at higher DPI (up to 280) on small text or equipment nameplates."
        )
    if remaining_visual:
        rem_preview = ", ".join(str(p) for p in remaining_visual[:20])
        suffix = "..." if len(remaining_visual) > 20 else ""
        notes.append(
            f"Additional scanned/visual page(s) not yet shown: {rem_preview}{suffix}. "
            f"Call inspect_pdf_pages(filename='{filename}', pages=[...]) to inspect them."
        )
    if render_error:
        notes.append(f"(Visual PDF rendering unavailable: {render_error})")

    body_text = "\n\n".join(text_sections)
    if not body_text:
        if rendered_pages:
            body_text = "(Scanned/image-based PDF with no text layer — read the attached visual page images.)"
        else:
            body_text = "(PDF contained no extractable text)"

    return {
        "text": "\n".join(notes) + "\n\n" + body_text,
        "page_count": total_pages,
        "text_page_count": text_page_count,
        "rendered_pages": rendered_pages,
    }


def render_pdf_pages_for_tool(
    raw: bytes,
    *,
    filename: str,
    pages: list[int],
    dpi: int = 200,
    crop: list[float] | None = None,
) -> dict[str, Any]:
    """On-demand high-DPI PDF page renderer for the inspect_pdf_pages tool."""
    clean_pages: list[int] = []
    seen: set[int] = set()
    for p in pages:
        try:
            num = int(p)
        except (TypeError, ValueError):
            continue
        if num >= 1 and num not in seen:
            seen.add(num)
            clean_pages.append(num)
        if len(clean_pages) >= MAX_INSPECT_PAGES_PER_CALL:
            break

    if not clean_pages:
        return {"ok": False, "error": "Provide at least one 1-based page number in 'pages'."}

    clamped_dpi = max(MIN_INSPECT_DPI, min(int(dpi or 200), MAX_INSPECT_DPI))
    max_dim = 1850 if len(clean_pages) <= 2 else 1500
    try:
        total, rendered = _render_pdfium_pages(
            raw,
            clean_pages,
            dpi=clamped_dpi,
            max_dim=max_dim,
            quality=86,
            crop=crop,
        )
    except Exception as exc:
        return {"ok": False, "error": f"Could not render PDF pages for '{filename}': {exc}"}

    if not rendered:
        return {
            "ok": False,
            "error": f"Requested page(s) {clean_pages} are out of range for '{filename}' ({total} pages).",
        }

    crop_note = f" (cropped to {crop})" if crop and len(crop) == 4 else ""
    visual_parts: list[dict[str, Any]] = []
    for item in rendered:
        visual_parts.append(
            {
                "type": "text",
                "text": f"[High-res visual page: {filename} — {item['label']} at {clamped_dpi} DPI{crop_note}]",
            }
        )
        visual_parts.append({"type": "image_url", "image_url": {"url": item["data_url"]}})

    return {
        "ok": True,
        "filename": filename,
        "page_count": total,
        "dpi": clamped_dpi,
        "crop": crop,
        "pages_rendered": [r["page"] for r in rendered],
        "note": "Rendered page images are attached in the immediately following message.",
        "_visual_parts": visual_parts,
    }


def extract_pptx_visual_images(raw: bytes, *, max_images: int = 8) -> list[dict[str, Any]]:
    """Extract embedded images from sparse-text PPTX slides so visual decks are readable."""
    images_out: list[dict[str, Any]] = []
    try:
        from pptx import Presentation

        prs = Presentation(io.BytesIO(raw))
        for idx, slide in enumerate(prs.slides[:60], start=1):
            slide_text_len = sum(
                len((s.text_frame.text or "").strip())
                for s in slide.shapes
                if getattr(s, "has_text_frame", False)
            )
            if slide_text_len >= 220:
                continue
            for shape in slide.shapes:
                if len(images_out) >= max_images:
                    return images_out
                if getattr(shape, "shape_type", None) == 13:  # MSO_SHAPE_TYPE.PICTURE
                    try:
                        img_obj = shape.image
                        blob = img_obj.blob
                        mime = img_obj.content_type or "image/png"
                        if len(blob) < 2048:
                            continue
                        data_url, _ = normalize_image_data_url(blob, mime, max_dim=1400)
                        images_out.append(
                            {
                                "page": idx,
                                "label": f"Slide {idx} image",
                                "data_url": data_url,
                            }
                        )
                    except Exception:
                        continue
    except Exception:
        return images_out
    return images_out
