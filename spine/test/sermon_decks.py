"""Generate two fictional decks for the optional native PowerPoint smoke.

From spine/ on a Mac with LibreOffice and the Swift toolchain:
    export SHOWTIME_TEST_DECKS="$(mktemp -d)"
    uv run --python 3.12 --with python-pptx test/sermon_decks.py
    npm run test:e2e -- presenter.e2e.ts -g 'revised PowerPoint'
"""
import os
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt


def write_deck(name, titles):
    ppt = Presentation()
    ppt.slide_width = Inches(16)
    ppt.slide_height = Inches(9)
    for n, title in enumerate(titles):
        slide = ppt.slides.add_slide(ppt.slide_layouts[6])
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor.from_string(["18363C", "24355A", "48384D"][n])
        for y, text, size, color in [(3.0, "SUNDAY  /  SERMON", 21, "76DFCC"), (3.8, title, 62, "FFF7DF"),
                                     (5.35, "A neighborhood gathering", 26, "D8EEF2")]:
            box = slide.shapes.add_textbox(Inches(1), Inches(y), Inches(14), Inches(1.3))
            paragraph = box.text_frame.paragraphs[0]
            paragraph.alignment = PP_ALIGN.CENTER
            paragraph.text = text
            paragraph.font.name = "Arial"
            paragraph.font.size = Pt(size)
            paragraph.font.color.rgb = RGBColor.from_string(color)
        slide.notes_slide.notes_text_frame.text = "Notes: " + title
    ppt.save(Path(os.environ["SHOWTIME_TEST_DECKS"]) / (name + ".pptx"))


if __name__ == "__main__":
    write_deck("Light for the Road", ["Light for the Road", "Make room for hope"])
    write_deck("Revision", ["Light for the Road", "Listen with patience", "Walk together"])
