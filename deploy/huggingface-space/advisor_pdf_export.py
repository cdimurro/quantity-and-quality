"""Render downloadable, text-extractable Advisor briefs."""

from __future__ import annotations

from pathlib import Path

# Use the same font metrics and glyph coverage locally and in the release image.
_FONT_DIR = Path(__file__).resolve().parent / "fonts"


def render_pdf(content: str) -> bytes:
    from fontTools.ttLib import TTFont
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    glyphs = {}
    for style, name in (("", "DejaVuSans.ttf"), ("B", "DejaVuSans-Bold.ttf")):
        path = _FONT_DIR / name
        pdf.add_font("Advisor", style=style, fname=str(path))
        with TTFont(path, lazy=True) as font:
            glyphs[style] = set(font.getBestCmap())

    for raw_line in content.splitlines():
        line = raw_line.expandtabs(4)
        if line.startswith("# "):
            style, size, height, text = "B", 15, 8, line[2:].strip()
        elif line.startswith("## "):
            style, size, height, text = "B", 12, 7, line[3:].strip()
        else:
            style, size, height, text = "", 11, 6, line if line.strip() else ""
        unsupported = {ord(char) for char in text} - glyphs[style]
        if unsupported:
            points = ", ".join(f"U+{code:04X}" for code in sorted(unsupported)[:5])
            raise ValueError(
                f"PDF font does not support {points}. Export as DOCX to retain the text."
            )

        pdf.set_font("Advisor", style, size)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(pdf.epw, height, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    return bytes(pdf.output())
