"""The Stage presentation queue and PowerPoint import."""
import contextlib
import io
import os
from pathlib import Path, PurePosixPath
import posixpath
import shutil
import sqlite3
import subprocess
import tempfile
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

MAX_UPLOAD = 25 * 1024 * 1024
MAX_SLIDES = 100
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


class PresentationError(ValueError):
    pass


def relationships(deck, part):
    path = PurePosixPath(part)
    name = str(path.parent / "_rels" / (path.name + ".rels"))
    if name not in deck.namelist():
        return {}
    return {
        rel.attrib["Id"]: posixpath.normpath(posixpath.join(str(path.parent), rel.attrib["Target"]))
        if not rel.attrib["Target"].startswith("/") else rel.attrib["Target"].lstrip("/")
        for rel in ET.fromstring(deck.read(name))
        if rel.get("TargetMode") != "External"
    }


def speaker_notes(pptx):
    """Read notes in presentation order. Only the speaker notes body belongs here."""
    try:
        with ZipFile(io.BytesIO(pptx)) as deck:
            if sum(info.file_size for info in deck.infolist()) > 200 * 1024 * 1024:
                raise PresentationError("This PowerPoint expands beyond the import limit.")
            part = "ppt/presentation.xml"
            root = ET.fromstring(deck.read(part))
            ordered = list(root.findall(f"{P}sldIdLst/{P}sldId"))
            if not 0 < len(ordered) <= MAX_SLIDES:
                raise PresentationError(f"Import between 1 and {MAX_SLIDES} slides at a time.")
            links = relationships(deck, part)
            notes = []
            for slide in ordered:
                slide_path = links[slide.attrib[R + "id"]]
                note = next((path for path in relationships(deck, slide_path).values()
                             if path.startswith("ppt/notesSlides/")), None)
                paragraphs = []
                if note:
                    for shape in ET.fromstring(deck.read(note)).iter(P + "sp"):
                        placeholder = shape.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
                        if placeholder is not None and placeholder.get("type") == "body":
                            paragraphs.extend(
                                "".join("\n" if node.tag == A + "br" else (node.text or "")
                                        for node in para.iter() if node.tag in (A + "t", A + "br"))
                                for para in shape.iter(A + "p")
                            )
                notes.append("\n".join(paragraphs)[:12000])
            return notes
    except (BadZipFile, KeyError, ET.ParseError, RuntimeError, NotImplementedError) as exc:
        raise PresentationError("Choose a readable .pptx PowerPoint file.") from exc


def render_powerpoint(pptx):
    notes = speaker_notes(pptx)
    office = shutil.which("soffice") or "/Applications/LibreOffice.app/Contents/MacOS/soffice"
    if not os.access(office, os.X_OK):
        raise PresentationError("Install LibreOffice on the Stage Mac to import PowerPoint.")
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        source = folder / "presentation.pptx"
        source.write_bytes(pptx)
        try:
            subprocess.run([office, "-env:UserInstallation=" + (folder / "profile").as_uri(),
                            "--headless", "--convert-to",
                            'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}',
                            "--outdir", directory, str(source)], check=True, capture_output=True, timeout=75)
            subprocess.run(["/usr/bin/swift", str(Path(__file__).with_name("presentation_pages.swift")),
                            str(source.with_suffix(".pdf")), directory], check=True, capture_output=True, timeout=45)
            images = sorted(folder.glob("slide-*.jpg"))
            if len(images) != len(notes):
                raise PresentationError("PowerPoint slide and speaker-note counts did not match.")
            if sum(image.stat().st_size for image in images) > 80 * 1024 * 1024:
                raise PresentationError("The rendered slides exceed the import limit.")
            return [(f"Slide {n}", "", note, image.read_bytes())
                    for n, (note, image) in enumerate(zip(notes, images), 1)]
        except (OSError, subprocess.SubprocessError) as exc:
            raise PresentationError("PowerPoint could not be rendered on this Mac.") from exc


class Queue:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS slides (
                id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, body TEXT, notes TEXT, image BLOB
            )""")
            db.execute("CREATE TABLE IF NOT EXISTS output (id INTEGER)")
            db.execute("DELETE FROM output")
            db.execute("INSERT INTO output VALUES (NULL)")

    @contextlib.contextmanager
    def connect(self):
        with contextlib.closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def state(self):
        with self.connect() as db:
            db.execute("BEGIN")
            slides = db.execute("SELECT id, title, body, notes, image IS NOT NULL AS image FROM slides ORDER BY id").fetchall()
            return {"slides": [dict(slide) for slide in slides], "live": db.execute("SELECT id FROM output").fetchone()[0]}

    def append(self, slides):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM slides").fetchone()[0] + len(slides) > MAX_SLIDES:
                raise PresentationError(f"The presentation can hold up to {MAX_SLIDES} slides.")
            db.executemany("INSERT INTO slides (title, body, notes, image) VALUES (?, ?, ?, ?)", slides)

    def change(self, asked):
        if not isinstance(asked, dict):
            raise PresentationError("Choose a slide action.")
        command = asked.get("command")
        if command == "add":
            fields = [asked.get(name, "") for name in ("title", "body", "notes")]
            if any(not isinstance(field, str) or len(field) > limit for field, limit in zip(fields, (120, 1200, 12000))):
                raise PresentationError("The slide text is too long.")
            title, body, notes = (field.strip() for field in fields)
            if not title and not body:
                raise PresentationError("Enter a title or slide text.")
            self.append([(title, body, notes, None)])
            return
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if command == "blank":
                db.execute("UPDATE output SET id = NULL")
                return
            live = db.execute("SELECT id FROM output").fetchone()[0]
            if command == "new":
                if live is not None:
                    raise PresentationError("Blank the output before starting a new presentation.")
                db.execute("DELETE FROM slides")
                return
            slide = asked.get("id")
            if command not in ("take", "remove") or type(slide) is not int or not 0 < slide < 2 ** 63:
                raise PresentationError("Choose a slide action.")
            if not db.execute("SELECT 1 FROM slides WHERE id = ?", (slide,)).fetchone():
                raise PresentationError("That slide is no longer in the presentation.")
            if command == "take":
                db.execute("UPDATE output SET id = ?", (slide,))
            elif live == slide:
                raise PresentationError("Blank the output before removing the live slide.")
            else:
                db.execute("DELETE FROM slides WHERE id = ?", (slide,))

    def output(self):
        with self.connect() as db:
            row = db.execute("""SELECT slides.id, title, body, image IS NOT NULL AS image
                                FROM slides JOIN output ON slides.id = output.id""").fetchone()
            return dict(row) if row else None

    def image(self, slide, live_only=False):
        with self.connect() as db:
            sql = "SELECT image FROM slides WHERE id = ?"
            if live_only:
                sql += " AND id = (SELECT id FROM output)"
            row = db.execute(sql, (slide,)).fetchone()
            return row[0] if row else None
