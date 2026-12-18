#!/usr/bin/env python3
"""Checks for the Stage presentation queue."""
import io
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from presentations import A, P, R, PresentationError, Queue, speaker_notes


class PresentationTests(unittest.TestCase):
    def test_extract_notes_in_deck_order_and_preserve_line_breaks(self):
        presentation, drawing, relations = (namespace[1:-1] for namespace in (P, A, R))
        pptx = io.BytesIO()
        with ZipFile(pptx, "w") as deck:
            deck.writestr("ppt/presentation.xml",
                          f'<p:presentation xmlns:p="{presentation}" xmlns:r="{relations}"><p:sldIdLst>'
                          '<p:sldId r:id="second"/><p:sldId r:id="first"/></p:sldIdLst></p:presentation>')
            deck.writestr("ppt/_rels/presentation.xml.rels",
                          '<Relationships><Relationship Id="first" Target="slides/slide1.xml"/>'
                          '<Relationship Id="second" Target="slides/slide2.xml"/></Relationships>')
            deck.writestr("ppt/slides/_rels/slide2.xml.rels",
                          '<Relationships><Relationship Id="notes" Target="../notesSlides/notesSlide2.xml"/></Relationships>')
            deck.writestr("ppt/notesSlides/notesSlide2.xml",
                          f'<p:notes xmlns:p="{presentation}" xmlns:a="{drawing}"><p:sp>'
                          '<p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr>'
                          '<p:txBody><a:p><a:r><a:t>Opening</a:t></a:r><a:br/>'
                          '<a:r><a:t>Pause</a:t></a:r></a:p></p:txBody></p:sp></p:notes>')
        self.assertEqual(speaker_notes(pptx.getvalue()), ["Opening\nPause", ""])

    def test_preview_is_private_and_restart_blanks_output(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "queue.sqlite3"
            queue = Queue(path)
            queue.change({"command": "add", "title": "Opening", "notes": "Private cue"})
            selected = queue.state()["slides"][0]
            self.assertEqual(selected["notes"], "Private cue")
            self.assertIsNone(queue.output())
            queue.change({"command": "take", "id": selected["id"]})
            self.assertEqual(queue.output(), {"id": selected["id"], "title": "Opening", "body": "", "image": 0})
            with self.assertRaisesRegex(PresentationError, "Blank"):
                queue.change({"command": "remove", "id": selected["id"]})
            reopened = Queue(path)
            self.assertIsNone(reopened.output())
            self.assertEqual(reopened.state()["slides"], [selected])

    def test_start_new_presentation_only_while_output_is_blank(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = Queue(Path(directory) / "queue.sqlite3")
            queue.change({"command": "add", "title": "First presentation"})
            first = queue.state()["slides"][0]["id"]
            queue.change({"command": "take", "id": first})
            with self.assertRaisesRegex(PresentationError, "Blank"):
                queue.change({"command": "new"})
            self.assertEqual(queue.state()["live"], first)
            queue.change({"command": "blank"})
            queue.change({"command": "new"})
            self.assertEqual(queue.state(), {"slides": [], "live": None})


if __name__ == "__main__":
    unittest.main()
