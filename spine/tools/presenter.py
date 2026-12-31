"""SHOWTIME's presenter: the song library, the service playlist, what is live on the screens, and
the MIDI cues that go with each slide. It is what ProPresenter does in a typical church booth.

Everything is kept in one folder (by default obs/pages/media/presenter/):

  songs.json     the library: each song's words in sections, its order, CCLI number and copyright
  service.json   the playlist for the service: songs, text slides, pictures and videos, in order
  settings.json  how the screens look, the CCLI licence, MIDI, and the output key
  media/         pictures and videos, named by their content's hash

What is live is kept in memory only. After a restart the screens start clear.

The outputs (the audience screen, the stage display and the lyrics overlay for the stream) read
the live state with the output key, which lets them read and nothing else. The operator's page
reads and changes everything with the pairing token, through the spine.
"""
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

LIBRARY_MOST = 3000          # songs in the library
SERVICE_MOST = 200           # items in a service
SECTIONS_MOST = 60           # sections in one song
SLIDES_MOST = 300            # slides in one item
TEXT_MOST = 200_000          # letters of a song's words
SONG_FILE_MOST = 8 * 1024 * 1024  # bytes of a song file to import (a ProPresenter file can hold pictures)
MEDIA_MOST = 2 * 1024 ** 3   # bytes of one picture or video
MESSAGE_MOST = 300
WAIT_MOST = 25.0             # seconds an output waits for news before asking again
PICTURES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp"}
VIDEOS = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}
MEDIA_NAME = re.compile(r"[0-9a-f]{24}\.(jpg|jpeg|png|gif|webp|mp4|m4v|mov|webm)")
ID = re.compile(r"[0-9a-f]{12}")

# Short names for sections, as an order line writes them ("V1 C V2 C B C"). Longest first.
SHORT = [("PC", "Pre-Chorus"), ("PRE", "Pre-Chorus"), ("IN", "Interlude"), ("INST", "Instrumental"), ("END", "Ending"),
         ("V", "Verse"), ("C", "Chorus"), ("B", "Bridge"), ("T", "Tag"), ("I", "Intro"), ("O", "Outro"), ("E", "Ending"),
         ("R", "Refrain"), ("CODA", "Coda")]
KINDS = ["Verse", "Chorus", "Pre-Chorus", "Bridge", "Tag", "Intro", "Outro", "Ending", "Interlude", "Instrumental",
         "Refrain", "Coda", "Vamp", "Turnaround", "Hook", "Post-Chorus", "Blank"]
COLORS = {"Verse": "#3f7bd9", "Chorus": "#d9476b", "Pre-Chorus": "#e08a2e", "Post-Chorus": "#c9572c", "Bridge": "#8a55d6",
          "Tag": "#2f9e6a", "Hook": "#2f9e6a", "Vamp": "#2f9e6a", "Intro": "#6b7686", "Outro": "#6b7686", "Ending": "#6b7686",
          "Interlude": "#6b7686", "Instrumental": "#6b7686", "Turnaround": "#6b7686", "Refrain": "#d9476b", "Coda": "#6b7686",
          "Blank": "#3a4250"}
HEADING = re.compile(r"^\s*\[([^\]\n]{1,40})\](?:\s+cue\s+(?:(\d{1,2})\s*[:/]\s*)?(\d{1,3})(?:\s+v(\d{1,3}))?)?\s*$", re.I)
LABEL_LINE = re.compile(r"^\s*(" + "|".join(re.escape(k) for k in KINDS) + r")(?:\s*(\d{1,2}))?\s*:?\s*$", re.I)
META = re.compile(r"^\s*(title|key|author|authors|ccli|ccli song|copyright|order|lines)\s*[:#]\s*(.*)$", re.I)
CHORD = re.compile(r"^[A-G](?:#|b)?(?:maj|min|m|M|dim|aug|sus|add)?\d*(?:sus\d*|add\d*|maj\d*|b\d+|#\d+)*(?:/[A-G](?:#|b)?)?$")
# A ChordPro tab block: {start_of_tab} (or {sot}), optionally with a label, up to {end_of_tab} (or {eot}).
# Everything inside the block is literal tab content, never words for the screens; the song's own
# source field keeps it for the musician. A marker that is only half a directive is refused, not guessed.
TAB_START = re.compile(r"^\s*\{\s*(start_of_tab|sot)\s*(?::[^\n]*?)?\s*\}\s*$", re.I)
TAB_END = re.compile(r"^\s*\{\s*(end_of_tab|eot)\s*\}\s*$", re.I)
TAB_START_BAD = re.compile(r"^\s*\{\s*(start_of_tab|sot)(?![\w])", re.I)
TAB_END_BAD = re.compile(r"^\s*\{\s*(end_of_tab|eot)(?![\w])", re.I)
CHORDPRO_DIRECTIVE = re.compile(r"^[^\S\n]*\{\s*(title|t|key|start_of_chorus|soc|comment|c|start_of_verse|sov)\s*[:}]", re.I | re.M)
# A tab marker counts even when it is only half written ({start_of_tab with no }), so a broken block
# is refused rather than read as words; like the markers themselves it must sit at the start of its
# line, and a brace phrase inside ordinary words never makes plain text ChordPro.
TAB_MARKER = re.compile(r"(?m)^[^\S\n]*\{\s*(start_of_tab|sot|end_of_tab|eot)(?![\w])", re.I)


def normalize_words(text):
    """The one form every reading of a song's words starts from: the line breaks of every kind — the
    pairs and singles, and the line separator some exports use — and a leading byte-order mark, all
    gone. parse_song reads its words in this form, so the decisions taken before a save (is it
    ChordPro, does it hold a tab block) take them on this form too, and see the same lines."""
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\u2028", "\n").lstrip("\ufeff")


def is_chordpro(text):
    """Whether text reads as ChordPro: any known directive, or a tab marker at the start of its line.
    What it decides: which songs chordpro_to_sections rewrites, and whether text pasted into the song
    editor becomes the song's source, as a file import's does."""
    text = normalize_words(text)
    return bool(CHORDPRO_DIRECTIVE.search(text) or TAB_MARKER.search(text))


def has_tab_block(text):
    """Whether the words hold a whole tab block. A ChordPro reading strips the block out of the
    words, so a song that already exists cannot take one: its source keeps the file's tab, or there
    is none, and either way the pasted block would be lost. Refused, not guessed at."""
    return any(TAB_START.match(line) for line in normalize_words(text).split("\n"))

def strip_tab_blocks(text):
    # Validate before passing the text to the existing chord parser; leave no
    # tab rows on audience slides or charts. Original source is kept separately.
    opened = 0
    words = []
    for number, line in enumerate(text.split("\n"), 1):
        if opened:
            if TAB_END.match(line):
                opened = 0
            continue
        if TAB_START_BAD.match(line):
            if not TAB_START.match(line):
                raise PresenterError(f"Line {number}: a tab marker like {{start_of_tab}} is not a whole directive, so the song was not imported.")
            opened = number
            continue
        if TAB_END_BAD.match(line):
            raise PresenterError(f"Line {number}: there is an {{end_of_tab}} with no {{start_of_tab}} open, so the song was not imported.")
        words.append(line)
    if opened:
        raise PresenterError(f"The tab block that opens at line {opened} with {{start_of_tab}} is never closed with {{end_of_tab}}, so the song was not imported.")
    return "\n".join(words)

DEFAULT_SETTINGS = {
    "linesPerSlide": 2,
    "ccliLicense": "",
    "theme": {"font": "system-ui", "size": 7.0, "color": "#ffffff", "background": "#000000", "backgroundMedia": "",
              "position": "center", "uppercase": False, "shadow": True},
    "lyrics": {"size": 5.0, "color": "#ffffff", "band": "rgba(0,0,0,0.55)", "position": "bottom"},
    "looks": [],
    "midi": {"output": "", "input": "", "inputMode": "off", "inputChannel": 0, "slideFrom": "note", "base": 0, "map": []},
}
TEXT_LOOKS = [
    {"name": "Twilight", "font": "system-ui", "color": "#ffffff", "background": "#182641"},
    {"name": "Paper", "font": "Georgia", "color": "#153b32", "background": "#f6f0e3"},
    {"name": "Terracotta", "font": "Georgia", "color": "#fff4e5", "background": "#793b29"},
    {"name": "Midnight", "font": "system-ui", "color": "#d4fbe9", "background": "#091217"},
]
INPUT_COMMANDS = ("next", "back", "clear", "clear-slide", "clear-media")


class PresenterError(ValueError):
    pass


def new_id():
    return secrets.token_hex(6)


def write_json(path, data):
    """Write a file whole or not at all: a crash halfway leaves the old file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix="." + path.name, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, indent=1)
        os.replace(name, path)
    except BaseException:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as error:
        raise PresenterError(f"{path.name} could not be read: {error}") from error


# ---- words ----
def kind_of(label):
    """The kind of a section label: "Verse 2" is a Verse, "Chorus" a Chorus, "Pre Chorus" a Pre-Chorus."""
    flat = re.sub(r"[\s\-]+", "", label.lower())
    for kind in sorted(KINDS, key=len, reverse=True):
        if flat.startswith(kind.lower().replace("-", "")):
            return kind
    return "Verse"


def color_of(label):
    return COLORS.get(kind_of(label), COLORS["Verse"])


def tidy_label(label):
    label = re.sub(r"\s+", " ", label.strip().rstrip(":")).strip()
    match = LABEL_LINE.match(label)
    if match:
        kind = next(k for k in KINDS if re.fullmatch(re.escape(k), match.group(1), re.I))
        return kind + (" " + str(int(match.group(2))) if match.group(2) else "")
    return label[:40]


def chord_line(line):
    tokens = line.split()
    return bool(tokens) and all(CHORD.match(token.strip("()|")) or token in ("|", "-", "/", "x2", "x3", "x4") for token in tokens)


FOOTERS = ("ccli song", "ccli license", "for use solely with the songselect", "note: reproduction")
NOTICES = ("©", "(c)", "(C)")


def footer_line(stripped):
    return stripped.lower().startswith(FOOTERS) or stripped.startswith(NOTICES)


def own_line(line):
    """A heading, a credit or a row of chords, which chords from the lines around it must not join."""
    return bool(HEADING.match(line) or LABEL_LINE.match(line) or footer_line(line.strip()) or chord_line(line))


def tidy_words(text):
    """Words with nothing the editor's text would lose: other line ends, and spaces after a line."""
    text = re.sub("\r\n|\r|\u2028", "\n", text)
    return "\n".join(line.rstrip() for line in text.split("\n")).strip("\n")


def literal(line):
    """A line of a section as song_text writes it. Words that parse_song would take for a heading, a
    chord line, a notice or a ChordPro directive ("Chorus", "A", "© ...", "{c: softly}") get a backslash
    in front, which it takes off."""
    stripped = line.strip()
    special = stripped.startswith(("\\", "{")) or HEADING.match(stripped) or LABEL_LINE.match(stripped) or chord_line(stripped) or footer_line(stripped)
    return "\\" + line if stripped and special else line


def cue_from(channel, note, velocity=None):
    cue = {"channel": int(channel or 1), "note": int(note), "velocity": int(velocity or 127)}
    return check_cue(cue)


def check_cue(cue):
    if cue is None:
        return None
    if not isinstance(cue, dict):
        raise PresenterError("A MIDI cue has a channel, a note and a velocity.")
    try:
        channel, note, velocity = int(cue.get("channel", 1)), int(cue["note"]), int(cue.get("velocity", 127))
    except (KeyError, TypeError, ValueError):
        raise PresenterError("A MIDI cue has a channel, a note and a velocity.") from None
    if not (1 <= channel <= 16 and 0 <= note <= 127 and 1 <= velocity <= 127):
        raise PresenterError("A MIDI cue's channel is 1 to 16, its note 0 to 127 and its velocity 1 to 127.")
    return {"channel": channel, "note": note, "velocity": velocity}


def cue_text(cue):
    if not cue:
        return ""
    text = f" cue {cue['channel']}:{cue['note']}"
    return text + (f" v{cue['velocity']}" if cue["velocity"] != 127 else "")


MUSIC_KEY = re.compile(r"[A-G][b#]?m?")
INLINE = re.compile(r"\[([A-G][#b]?(?:maj|min|dim|aug|sus|add|omit|no|alt|[mM0-9#b+°()/-])*(?:/[A-G][#b]?)?)\]")

# Marks in brackets that are music but not a chord SHOWTIME can use: a German H or a chord in other
# signs, a Nashville number, "N.C.", "x2".
MARK = re.compile(r"(?!Hmm?$)[A-H1-7](?:maj|min|dim|aug|sus|add|omit|no|alt|dom|[mM0-9#b\u266d\u266f+\u00b0\u00f8\u00d8\u0394\u2206*(),/-]|/[A-H])*|N\.?C\.?|x ?\d+|\d+ ?x")

# The many ways charts write a chord, for the formats where brackets hold chords.
_QUALITY = r"(?:major|minor|maj|min|ma|mi|m(?!m)|dim|aug|sus|add|omit|no|alt|dom|flat|sharp|[0-9#b\u266d\u266f+\u00b0\u00f8\u0394\u2206\u25b3*^])"
_NUMERAL = r"[b#\u266d\u266f]?(?:vii|vi|iv|v|iii|ii|i|[1-7])"
_LETTER = r"(?:[cdfga]is|[cdg]es|(?-i:[A-H]))"
_ONE_ROOT = r"(?:[cdfga]is|[cdg]es|[ea]s|do|re|mi|fa|sol|la|si|" + _NUMERAL + r"|[a-h])"
ONE_CHORD, LETTER_CHORD, NUMERAL_CHORD = (re.compile(rf"{root}{_QUALITY}*(?:/{_ONE_ROOT}{_QUALITY}*)*", re.I) for root in (_ONE_ROOT, _LETTER, _NUMERAL))
SMALL_CHORD = re.compile(rf"[a-h]{_QUALITY}*(?:/[a-h]{_QUALITY}*)?", re.I)
SOLFEGE = re.compile(rf"(?:do|re|mi|fa|sol|la|si){_QUALITY}*", re.I)
SURE_SOLFEGE = re.compile(rf"sol|(?:do|re|mi|fa|sol|la|si){_QUALITY}+", re.I)   # "Do Sol" and "Lam Fa" are chords, "Do re mi" is sung
EXTENSION = re.compile(rf"(?=.*\d){_QUALITY}+", re.I)   # the "(add9)" of "Em7 (add9)"
COUNT = re.compile(r"[x\u00d7]?\d+|\d+(?:[x\u00d7]|st|nd|rd|th)", re.I)
# Words a chart writes for the band. JOINING ones mark nothing by themselves: "[No]" and "[Only]" are sung.
SECTION_WORDS = {word.lower() for kind in KINDS if kind != "Blank" for word in (kind, kind.replace("-", ""), kind + "s")} | {"solo"} | set(
    "vs pc verso estrofa coro puente refrao ponte strophe brucke schluss couplet pont refrein brug vers refrang brygga".split())   # and in other languages
CHORUSES = {"chorus", "choruses", "refrain", "refrains", "coro", "refrao", "refrein", "refrang"}
BAND_WORDS = {"nc", "n/c", "chord", "chords", "dc", "ds", "fine", "tacet", "capo", "key", "repeat", "rpt", "break", "breakdown", "riff", "lick",
              "build", "pre", "post", "ch", "lib", "rit", "hold", "stop", "drums", "segno", "bars", "modulate", "instruments"}
JOINING = {"no", "to", "of", "and", "al", "only", "play", "time", "times", "x", "last", "final", "first", "middle", "change", "major", "minor", "flat",
           "sharp", "ad", "guitar", "piano", "drum", "bass", "band", "musical", "double", "half", "full", "bar", "with", "then", "for", "in", "on", "go", "end", "beat", "beats"}
CHART_WORDS = SECTION_WORDS | BAND_WORDS | JOINING
CREDIT = re.compile(r"\*|(?:written|words|music|lyrics|arranged|arr\.?) by\b|words (?:and|&) music\b|ccli\b|copyright\b|\u00a9|let ring$|last time$", re.I)
SECTION_START = re.compile(r"(?:pre|post)?[ -]?(?:" + "|".join(sorted(SECTION_WORDS)) + r")(?: ?\d+[a-z]?\b| ?(?-i:[A-D]|I{1,3}|IV|VI{0,3})$| (?:one|two|three|four|five|six)$| ?[-\u2013\u2014:(,/|=;+]| w/)", re.I)


def unaccented(text):
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def bracket_words(inside):
    """The parts of a bracket: "Em7 (add9)" is Em7 and add9, "N.C." is NC, "G->D" is G and D."""
    plain = unaccented(inside).replace("\u266e", "")
    return [word for word in re.split(r"[^\w#\u266d\u266f+\u00b0\u0394\u2206\u25b3*^/]+", re.sub(r"\.(?=\w\b)|\.$", "", plain)) if word.strip("/*_")]


BETWEEN = ("Intro", "Outro", "Ending", "Interlude", "Instrumental", "Turnaround", "Vamp")


def section_name(inside, alone=False):
    """"Final Chorus x2" and "Verse 2 - Women only" name a section. "chorus of angels" is sung. alone
    says the bracket is by itself on its line, where "Down Chorus" names one too."""
    inside = " ".join(unaccented(inside).split())
    if inside.lower() in ("blank", "final", "fin") or SECTION_START.match(inside):
        return True
    words = [re.sub(r"(?<=[a-z])\d+$", "", word.lower()) for word in bracket_words(inside)]
    if alone and len(words) == 2 and words[1] in SECTION_WORDS and words[0] not in ("a", "the", "my", "your", "our", "this", "his", "in", "of"):
        return True
    return any(word in SECTION_WORDS for word in words) and all(word in CHART_WORDS or COUNT.fullmatch(word) for word in words)


def chart_mark(inside):
    """Whether the text of a bracket is for the band, where brackets hold chords: every part of it is
    a chord, a count or a word charts use. One other word and it is sung, like "Selah x2"."""
    if CREDIT.match(inside) or section_name(inside):
        return True
    words = bracket_words(inside)
    if len(words) < 2 and all(ONE_CHORD.fullmatch(word) for word in words):
        return True
    counts = [bool(COUNT.fullmatch(word) or EXTENSION.fullmatch(word)) for word in words]
    if any(all(count or chord.fullmatch(word) for word, count in zip(words, counts)) for chord in (NUMERAL_CHORD, SMALL_CHORD)):
        return True
    if any(SURE_SOLFEGE.fullmatch(word) for word in words) and all(count or SOLFEGE.fullmatch(word) for word, count in zip(words, counts)):
        return True
    # Letters are capitals here, and numerals never mix with words, so "I am", "I Am" and "I hold" are sung.
    marks = [count or word.lower() in BAND_WORDS or bool(LETTER_CHORD.fullmatch(word)) for word, count in zip(words, counts)]
    return any(marks) and all(mark or word.lower() in JOINING for word, mark in zip(words, marks))


def sung_line(line, chords):
    """A line of a song file with its bracketed text sorted by how it looks. What INLINE matches is a
    chord and stays for the chart. Other marks are not sung and are taken out. Anything else, like
    "[Selah]", is words. chords says the format keeps its chords in brackets, so every way to write
    one counts (chart_mark); without it only plain ones do (MARK). None if only marks were on the line."""
    def keep(match):
        inside = match[0][1:-1].strip()
        if INLINE.fullmatch(match[0]):
            return match[0]
        if chords:
            music = chart_mark(inside)
        else:
            music = MARK.fullmatch(inside) or all(MARK.fullmatch(part) or not any(c.isalpha() for c in part) for part in inside.split())
        return "" if music else match[0]
    kept = re.sub(r"\[[^\[\]\n]*\]", keep, line)
    if kept == line:
        return line.rstrip()
    return kept.replace("  ", " ").rstrip() if kept.strip() else None


def separate_music(section, chart):
    """Keep the annotated master for editing and reflow. Audience words never include chord labels."""
    words = INLINE.sub("", chart)
    section["text"] = words
    if words != chart:
        section["chart"] = chart
    else:
        section.pop("chart", None)


def align_chords(row, words):
    width = len(words)
    for token in reversed(list(re.finditer(r"\S+", row.expandtabs()))):
        chord = token.group().strip("()|")
        if CHORD.fullmatch(chord):
            at = min(token.start(), width)
            words = words[:at] + "[" + chord + "]" + words[at:]
    return words


def parse_song(text, name=""):
    """Read a song from text. It understands, in this order:

    - ChordPro ({title: ...}, {start_of_chorus}, {comment: Verse 2}, chords in [brackets]);
    - SHOWTIME's own form: "Title: ..." lines, then sections under [Verse 1] headings, with an
      optional MIDI cue on the heading ("[Chorus] cue 1:60"). A backslash in front of a line in a
      section keeps it as words ("\\Chorus");
    - a SongSelect lyrics file: the title on the first line, sections under lines that say
      "Verse 1", "Chorus" and so on, and the CCLI number and copyright at the end;
    - plain words with blank lines between verses, where a verse that comes back is the same section.

    Chords are kept separately for the confidence screen. Returns a song without an id."""
    if not isinstance(text, str):
        raise PresenterError("A song is text.")
    text = normalize_words(text)
    if len(text) > TEXT_MOST:
        raise PresenterError("That song is too long.")
    song = {"title": "", "author": "", "ccli": "", "copyright": "", "order": "", "lines": 0, "sections": []}
    # A tab marker makes a file ChordPro even when it is only half written ({start_of_tab with no }),
    # so a broken block is refused rather than read as words; see is_chordpro for the rule.
    chordpro = is_chordpro(text)
    if chordpro:
        text = chordpro_to_sections(strip_tab_blocks(text), song)
    lines = text.split("\n")
    sections, current, body = [], None, []
    footer = after_number = False
    first = next((i for i, line in enumerate(lines) if line.strip()), None)

    def close():
        if current is not None:
            sections.append({"label": current[0], "text": "\n".join(body).strip("\n"), "cue": current[1]})

    pending = None
    has_headings = any(HEADING.match(line) or LABEL_LINE.match(line) for line in lines)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            pending = None
            if current is not None:
                body.append("")
            continue
        if (current is not None or chordpro) and not footer and stripped.startswith("\\"):   # words as they are: see literal()
            if current is None:
                current, body = ("Verse", None), []
            words = line.replace("\\", "", 1).rstrip()
            body.append(align_chords(pending, words) if pending else words)
            pending = None
            continue
        low = stripped.lower()
        if footer_line(stripped):
            footer = True
            after_number = low.startswith("ccli song")
            number = re.search(r"ccli song\s*(?:#|no\.?|number)?\s*(\d+)", low)
            if number:
                song["ccli"] = number.group(1)
            if stripped.startswith(NOTICES):
                song["copyright"] = (song["copyright"] + " " if song["copyright"] else "") + stripped.lstrip("©").replace("(c)", "").replace("(C)", "").strip()
            continue
        if footer:
            if after_number and not song["author"]:
                song["author"] = stripped.replace(" | ", ", ")[:200]
            after_number = False
            continue
        meta = META.match(stripped)
        if meta and current is None:
            key, value = meta.group(1).lower(), meta.group(2).strip()
            if key in ("title",):
                song["title"] = value
            elif key in ("author", "authors"):
                song["author"] = value
            elif key in ("ccli", "ccli song"):
                song["ccli"] = re.sub(r"\D", "", value)
            elif key == "key" and MUSIC_KEY.fullmatch(value):
                song["key"] = value
            elif key == "copyright":
                song["copyright"] = value
            elif key == "order":
                song["order"] = value
            elif key == "lines":
                song["lines"] = int(value) if value.isdigit() else -1 if value.lower().startswith("as written") else 0
            continue
        heading = HEADING.match(stripped)
        label = LABEL_LINE.match(stripped)
        if heading or label:
            pending = None
            close()
            cue = None
            if heading:
                name_ = tidy_label(heading.group(1))
                if heading.group(3):
                    cue = cue_from(heading.group(2), heading.group(3), heading.group(4))
            else:
                name_ = tidy_label(stripped)
            current, body = (name_, cue), []
            continue
        if chord_line(stripped):
            pending = line
            continue
        if current is None:
            # Words before any heading. In a SongSelect file the first line is the title.
            if not chordpro and index == first and has_headings and not song["title"]:
                song["title"] = stripped
                continue
            if has_headings and not chordpro:
                continue   # stray lines above the first section (an author line in some exports)
            current, body = ("Verse", None), []
        body.append(align_chords(pending, line.rstrip()) if pending else line.rstrip())
        pending = None
    close()
    if not has_headings and sections:
        sections = stanzas_to_sections(sections[0]["text"])
    sections = [s for s in sections if s["text"].strip() or kind_of(s["label"]) == "Blank"]
    if not sections:
        raise PresenterError("No words were found in that song.")
    if len(sections) > SECTIONS_MOST:
        raise PresenterError(f"A song can have up to {SECTIONS_MOST} sections.")
    # Two sections with the same label: number them so the order can name each.
    seen = {}
    for section in sections:
        separate_music(section, section["text"])
        seen[section["label"]] = seen.get(section["label"], 0) + 1
    counts = {}
    for section in sections:
        if seen[section["label"]] > 1 and not re.search(r"\d$", section["label"]):
            counts[section["label"]] = counts.get(section["label"], 0) + 1
            section["label"] = f"{section['label'][:36].strip()} {counts[section['label']]}"
    if chordpro:   # a chart writes "[Chorus 1]" again each time it is sung
        used = set()
        for section in sections:
            base, number = section["label"], 2
            while section["label"].lower() in used:
                section["label"], number = f"{base[:36].strip()} {number}", number + 1
            used.add(section["label"].lower())
    song["sections"] = sections
    if not song["title"]:
        song["title"] = re.sub(r"\.(txt|cho|chopro|chordpro|pro)$", "", Path(name).name, flags=re.I) if name else "Untitled song"
    song["title"] = song["title"][:120]
    return song


MOVED = "\x02"   # around chords from outside a stanza, put on its words


def chordpro_to_sections(text, song):
    out = []
    pending = []
    far = 0           # how many of pending are above a blank line or a tempo, so not the next words' own
    credits = False   # below a CCLI or copyright line, where parse_song reads no more words
    unsung = set()    # where out has a credit, which chords must not join
    seen = 0          # how far out has been looked at for its first words
    named = set()   # where out has a heading that came from a bracket

    def place_row(words, row):
        """words with the plain chords of out[row], if it is a row of them, put in before more go beside them."""
        if row < 0 or not chord_line(out[row]):
            return words
        slash = words.startswith("\\")
        return "\\" * slash + align_chords(out.pop(row), words[slash:])

    def beside(far):
        """The pending chords as they go beside words, the first far of them marked as moved."""
        return (MOVED + "".join(pending[:far]) + MOVED if far else "") + "".join(pending[far:])

    def flush():
        """Chords with no words after them in their part go on the end of the last words. A part that
        is only chords (an intro) keeps them on a line of their own; one alone would read as a heading."""
        last = next((i for i in range(len(out) - 1, -1, -1) if out[i].strip()), None)
        if pending and last is not None and last not in unsung and not own_line(out[last]):
            before = len(out)
            words = place_row(out[last], last - 1)
            out[last - (before - len(out))] = words + beside(len(pending) if last < before - 1 else 0)
        elif len(pending) > 1:
            out.append(" ".join(pending))
        pending.clear()

    for line in text.replace(MOVED, " ").split("\n"):
        far = min(far, len(pending))
        if line.lstrip().startswith("#"):
            continue
        directive = re.match(r"^\s*\{\s*([a-z_]+)\s*(?::\s*(.*?))?\s*\}\s*$", line, re.I)
        # A tempo or a key leaves the chords above it waiting for the words below.
        heads = directive and re.match(r"(start|end)_of_|[se]o[a-z]$|c$|comment|c[ib]$", directive[1], re.I)
        if not directive:
            head = re.match(r"\s*\[([^\[\]\n]{1,120})\]", line)
            if head and section_name(head[1], alone=not line[head.end():].strip()):   # brackets around a section's name head that section
                flush()
                named.add(len(out))
                out.append("[" + head[1].strip()[:40].strip() + "]")
                line = line[head.end():].lstrip()
                if not line:
                    continue
            line = sung_line(line, chords=True)
            if line is None:
                continue
            # Chords on a line of their own go to the start of the next words in the same stanza.
            if line.strip() and not INLINE.sub("", line).strip():
                if not credits:
                    pending.extend(m[0] for m in INLINE.finditer(line))
                continue
            if footer_line(line.strip()):
                flush()
                credits = True
            while seen < len(out) and (not out[seen].strip() or seen in unsung or chord_line(out[seen])):
                seen += 1
            if line.strip() and (credits or seen >= len(out) and META.match(line)):
                unsung.add(len(out))
                out.append(line)
                continue
        if pending and line.strip() and not directive and not (LABEL_LINE.match(line) or footer_line(line.strip()) or chord_line(line)):
            line = beside(far) + place_row(line, len(out) - 1).replace("\\", "", 1 if line.lstrip().startswith("\\") else 0)
            pending.clear()
        elif heads or not directive and (line.strip() or out and out[-1].strip() and len(out) - 1 not in unsung and not own_line(out[-1])):   # else they wait for the next words
            flush()
        elif pending:
            far = len(pending)
            if not directive:
                continue
        if directive:
            key, value = directive.group(1).lower(), (directive.group(2) or "").strip()
            if key in ("title", "t"):
                song["title"] = value
            elif key in ("artist", "composer", "lyricist", "subtitle", "st"):
                song["author"] = song["author"] or value
            elif key == "key" and MUSIC_KEY.fullmatch(value):
                song["key"] = value
            elif key == "copyright":
                song["copyright"] = value
            elif key == "ccli":
                song["ccli"] = re.sub(r"\D", "", value)
            elif key in ("start_of_chorus", "soc"):
                out.append("[" + (value or "Chorus") + "]")
            elif key in ("start_of_verse", "sov"):
                out.append("[" + (value or "Verse") + "]")
            elif key in ("start_of_bridge", "sob"):
                out.append("[" + (value or "Bridge") + "]")
            elif key in ("comment", "c", "comment_italic", "ci", "comment_box", "cb") and value:
                out.append("[" + value + "]")
            continue
        line = line.replace("  ", " ")
        out.append("\\" + line if HEADING.match(line) else line)   # "[Selah]" alone on a line is sung
    flush()
    # A chart that names no verse, only its intro or its chorus, still has verses: they are found by their blank lines.
    if named and not any((HEADING.match(line) or LABEL_LINE.match(line)) for i, line in enumerate(out) if i not in named):
        between = {i for i in named if kind_of(out[i][1:]) in BETWEEN or "solo" in out[i].lower()}
        choruses = {i for i in named if any(word.lower() in CHORUSES for word in bracket_words(out[i]))}
        if between == named:
            for i in named:
                out[i] = ""
        elif between | choruses == named:
            full, sung = [], None   # sung: lines so far in this part, None before the first name
            for i, line in enumerate(out):
                if i in named:
                    after = next((later for later in out[i + 1:] if later.strip()), "")
                    only_chords = i in between and not INLINE.sub("", after).strip()
                    if i in between and not only_chords and not HEADING.match(after):
                        line = "[Verse]"   # its chords went to the start of these words
                    sung = 1 if only_chords else 0
                elif INLINE.sub("", line).strip() and not footer_line(line.strip()):
                    if sung and not out[i - 1].strip():
                        full.append("[Verse]")
                    sung = None if sung is None else sung + 1
                full.append(line)
            out = full
    if any(HEADING.match(line) or LABEL_LINE.match(line) for line in out):
        out = [line.replace(MOVED, "") for line in out]
    return "\n".join(out)   # else stanzas_to_sections reads the marks


def stanzas_to_sections(text):
    """Plain words with blank lines between verses. A stanza that comes back word for word is the
    same section (the chorus, usually), so it is written once and named in the order twice."""
    stanzas = [s.strip("\n") for s in re.split(r"\n\s*\n", text) if s.strip()]

    def same(stanza):   # an interlude's chords, put on the words beside it, are not the stanza's own
        return re.sub(r"\W+", "", re.sub(f"{MOVED}[^{MOVED}]*{MOVED}", "", stanza).lower())

    counts = {}
    for stanza in stanzas:
        key = same(stanza)
        counts[key] = counts.get(key, 0) + 1
    sections, made = [], {}
    verse = 0
    for stanza in stanzas:
        key = same(stanza)
        if key in made:
            continue
        if counts[key] > 1:
            label = "Chorus" if "Chorus" not in made.values() else f"Chorus {sum(1 for v in made.values() if v.startswith('Chorus')) + 1}"
        else:
            verse += 1
            label = f"Verse {verse}"
        made[key] = label
        sections.append({"label": label, "text": stanza.replace(MOVED, ""), "cue": None})
    order = [made[same(s)] for s in stanzas]
    if any(counts[k] > 1 for k in counts):
        sections[0]["_order"] = order
    return sections


def finish(parsed):
    """A parsed song whose verses came back (plain words) gets the order they were sung in."""
    order = parsed["sections"][0].pop("_order", None)
    if order and not parsed["order"]:
        parsed["order"] = " ".join(short_of(label) for label in order)
    return parsed


def song_text(song):
    """The words of a song in SHOWTIME's own form, for the editor. parse_song reads it back."""
    head = [f"Title: {song['title']}"]
    for key, name in (("key", "Key"), ("author", "Author"), ("ccli", "CCLI"), ("copyright", "Copyright"), ("order", "Order")):
        if song.get(key):
            head.append(f"{name}: {song[key]}")
    if song.get("lines"):
        head.append("Lines: as written" if song["lines"] < 0 else f"Lines: {song['lines']}")
    parts = ["\n".join(head)]
    for section in song["sections"]:
        words = "\n".join(literal(line) for line in section.get("chart", section["text"]).split("\n"))
        parts.append(f"[{section['label']}]{cue_text(section.get('cue'))}\n{words}")
    return "\n\n".join(parts) + "\n"


def short_of(label):
    """"Verse 2" -> "V2", "Chorus" -> "C", "Pre-Chorus" -> "PC"."""
    kind = kind_of(label)
    short = next((s for s, k in SHORT if k == kind and s not in ("PRE", "INST", "END", "CODA")), kind[:3].upper())
    number = re.search(r"(\d+)\s*$", label)
    return short + (number.group(1) if number else "")


def resolve_order(song):
    """The sections in the order they are sung. The order line names them by label or short name
    ("V1 C V2 C B C", or "Verse 1, Chorus, ..."); an empty order sings them as written."""
    sections = song["sections"]
    order = (song.get("order") or "").strip()
    if not order:
        return list(range(len(sections)))
    by_label = {s["label"].lower(): i for i, s in enumerate(sections)}
    by_short = {}
    for i, section in enumerate(sections):
        by_short.setdefault(short_of(section["label"]).lower(), i)
        # "V" names Verse 1 when there is no plain "Verse", "C" names Chorus 1, and so on.
        bare = re.sub(r"\d+$", "", short_of(section["label"])).lower()
        by_short.setdefault(bare, i)
    if order.lower() in by_label:
        return [by_label[order.lower()]]   # one full label, such as "Verse 1", is not two short names
    tokens = [t.strip() for t in (order.split(",") if "," in order else order.split()) if t.strip()]
    found = []
    for token in tokens:
        key = token.lower()
        index = by_label.get(key, by_short.get(key.replace(" ", "")))
        if index is None:
            raise PresenterError(f'The order names "{token}", and the song has no such section.')
        found.append(index)
    return found


BLANK = "(blank)"   # a slide of its own with no words: the screen clears there


def lines_per(song, lines_default):
    return int(song.get("lines") or 0) or int(lines_default or 0)


def section_pieces(text, per):
    """How a section's words become slides. Returns the rows of each chunk (a blank line starts a
    chunk) and, for each slide, (chunk, first row, row after the last). A chunk longer than per
    lines is cut into slides of per lines."""
    chunks = [[r for r in c.split("\n") if r.strip()] for c in re.split(r"\n\s*\n", text) if c.strip()] or [[]]
    pieces = []
    for at, rows in enumerate(chunks):
        if per > 0 and len(rows) > per:
            pieces.extend((at, i, min(i + per, len(rows))) for i in range(0, len(rows), per))
        else:
            pieces.append((at, 0, len(rows)))
    return chunks, pieces


def plan_music(entry, song):
    """Only borrow positions from the planned arrangement where both section and words match."""
    if not entry.get("chart"):
        return {}
    try:
        chart = check_song(finish(parse_song(entry["chart"])))
    except PresenterError:
        return {}
    source = chart.get("key") or entry.get("sourceKey") or ""
    if not MUSIC_KEY.fullmatch(source) or (song.get("key") and song["key"] != source):
        return {}
    lyrics = {(s["label"], s["text"]) for s in song["sections"]}
    matches = {s["label"]: s["chart"] for s in chart["sections"]
               if s.get("chart") and (s["label"], s["text"]) in lyrics}
    return {"sourceKey": source, "sections": matches} if matches else {}


def song_slides(song, lines_default, most=SLIDES_MOST):
    """Each slide of a song, in order. Inside a section a blank line starts a new slide; a run of
    lines longer than the song's lines per slide is cut into slides of that many lines."""
    per = lines_per(song, lines_default)
    slides = []
    for place, index in enumerate(resolve_order(song)):
        section = song["sections"][index]
        chunks, cut = section_pieces(section.get("chart", section["text"]), per)
        pieces = ["\n".join(chunks[at][a:b]) for at, a, b in cut]
        later = section.get("cues") or {}
        for n, piece in enumerate(pieces):
            chart = piece
            piece = INLINE.sub("", chart)
            blank = piece.strip().lower() == BLANK
            if blank:
                piece = ""
            slides.append({"label": section["label"], "text": piece, "color": color_of(section["label"]), "blank": blank,
                           "section": index, "part": place, "piece": n,
                           "cue": section.get("cue") if n == 0 else later.get(str(n))})
            if piece != chart and not blank:
                slides[-1]["chart"] = chart
            source = section.get("borrowedKey") or song.get("key")
            if source:
                slides[-1]["sourceKey"] = slides[-1]["key"] = source
            if section.get("borrowedKey"):
                slides[-1]["borrowed"] = True
    if most is not None and len(slides) > most:
        raise PresenterError(f"A song can have up to {most} slides at {per or 'any'} lines a slide.")
    return slides


def check_song(song):
    """A song as the library keeps it, from what a page sent."""
    if not isinstance(song, dict):
        raise PresenterError("Send a song.")
    fields = {}
    for key, most in (("title", 120), ("author", 200), ("ccli", 12), ("copyright", 300), ("order", 400)):
        value = song.get(key, "")
        if not isinstance(value, str) or len(value) > most:
            raise PresenterError(f"The song's {key} is too long.")
        fields[key] = value.strip()
    if song.get("key"):
        if not isinstance(song["key"], str) or not MUSIC_KEY.fullmatch(song["key"]):
            raise PresenterError("Use a song key like G, Bb or F#m.")
        fields["key"] = song["key"]
    if fields["ccli"] and not fields["ccli"].isdigit():
        raise PresenterError("A CCLI song number is digits only.")
    lines = song.get("lines", 0)
    if type(lines) is not int or not -1 <= lines <= 12:
        raise PresenterError("Lines per slide is -1 (as written), 0 (the service's setting) or up to 12.")
    sections = song.get("sections")
    if not isinstance(sections, list) or not 0 < len(sections) <= SECTIONS_MOST:
        raise PresenterError(f"A song has 1 to {SECTIONS_MOST} sections.")
    kept = []
    for section in sections:
        if not isinstance(section, dict) or not isinstance(section.get("label"), str) or not isinstance(section.get("text"), str):
            raise PresenterError("Each section has a label and words.")
        label = tidy_label(section["label"])
        if not label:
            raise PresenterError("Each section needs a label.")
        later = section.get("cues") or {}
        if not isinstance(later, dict) or len(later) > SLIDES_MOST or not all(k.isdigit() and 0 < int(k) < SLIDES_MOST for k in later):
            raise PresenterError("A section's slide cues are numbered by slide.")
        words = tidy_words(section["text"])
        if len(words) > SECTION_TEXT_MOST:
            raise PresenterError(f'The section "{label}" is longer than {SECTION_TEXT_MOST:,} characters. Split it into more sections.')
        kept.append({"label": label, "text": words, "cue": check_cue(section.get("cue"))})
        chart = section.get("chart", words)
        if not isinstance(chart, str) or len(chart) > SECTION_TEXT_MOST:
            raise PresenterError("Check the length of the chord chart.")
        separate_music(kept[-1], tidy_words(chart))
        later = {k: check_cue(c) for k, c in later.items()}
        later = {k: c for k, c in later.items() if c}
        if later:
            kept[-1]["cues"] = later
    if len({s["label"].lower() for s in kept}) != len(kept):
        raise PresenterError("Two sections have the same label. Number them (Chorus 1, Chorus 2).")
    if not fields["title"]:
        raise PresenterError("A song needs a title.")
    source = song.get("source")
    if source is not None:
        if not isinstance(source, str):
            raise PresenterError("The song's original source is text.")
        if len(source) > TEXT_MOST:
            # Kept exactly or not at all: the source is never cut short to fit.
            raise PresenterError("The song's original source is longer than the library keeps, so the song was not saved.")
    made = dict(fields, lines=lines, sections=kept)
    if source is not None:
        made["source"] = source
    resolve_order(made)   # an order naming a missing section is refused now, not on Sunday
    made["arrangements"] = check_arrangements(made, song.get("arrangements") or {})
    look = song.get("look", "")
    if not isinstance(look, str) or len(look) > LOOK_NAME_MOST:
        raise PresenterError("Choose a look by its name.")
    made["look"] = look.strip()
    return made


SECTION_TEXT_MOST = 20_000
ARRANGEMENTS_MOST = 20
ARRANGEMENT_NAME_MOST = 60
LOOK_NAME_MOST = 60
LOOKS_MOST = 20


def check_arrangement_name(name):
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > ARRANGEMENT_NAME_MOST:
        raise PresenterError(f"Give the arrangement a name of up to {ARRANGEMENT_NAME_MOST} characters.")
    return name.strip()


def check_arrangements(song, given):
    """A song's named arrangements: each a name and an order of its sections ("Christmas Eve": "V1 C V2 C C")."""
    if not isinstance(given, dict) or len(given) > ARRANGEMENTS_MOST:
        raise PresenterError(f"A song keeps up to {ARRANGEMENTS_MOST} arrangements.")
    kept = {}
    for name, order in given.items():
        name = check_arrangement_name(name)
        if not isinstance(order, str) or not order.strip() or len(order) > 400:
            raise PresenterError(f'The arrangement "{name}" needs an order of its sections.')
        resolve_order(dict(song, order=order))
        kept[name] = order.strip()
    return kept


def edit_section(text, per, piece, change):
    """Change one slide of a section's words and give the section's new words. change gets the
    chunks (lists of rows) and the slide's (chunk, first row, end row) and edits the chunks in place."""
    chunks, cut = section_pieces(text, per)
    if type(piece) is not int or not 0 <= piece < len(cut):
        raise PresenterError("That slide is no longer in the song. Choose it again.")
    change(chunks, cut[piece])
    kept = ["\n".join(rows) for rows in chunks if any(r.strip() for r in rows)]
    if not kept:
        raise PresenterError("A section needs words. To take the section out, change the order, or delete it in the song editor.")
    return "\n\n".join(kept)


def text_slides(text):
    if not isinstance(text, str) or len(text) > 50_000:
        raise PresenterError("The slide text is too long.")
    slides = [s.strip("\n") for s in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if s.strip()]
    if len(slides) > SLIDES_MOST:
        raise PresenterError(f"An item can have up to {SLIDES_MOST} slides.")
    return slides


def check_clock(value):
    """A time of day as H:MM or HH:MM, on the 24-hour clock."""
    match = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", str(value or "").strip())
    if not match:
        raise PresenterError("Give the time the countdown ends, like 9:45 or 18:30.")
    return f"{int(match.group(1))}:{match.group(2)}"


def check_words(value):
    if not isinstance(value, str) or len(value) > 200:
        raise PresenterError("The countdown's words are too long.")
    return value.strip()


def check_then(value):
    if value not in ("stay", "next"):
        raise PresenterError("At zero a countdown stays, or goes to the next slide.")
    return value


def check_style(value):
    if value not in ("full", "lower"):
        raise PresenterError("Text fills the screen or sits as a lower third.")
    return value


def check_advance(value):
    if type(value) is not int or not 0 <= value <= 3600:
        raise PresenterError("Slides move on every 0 (never) to 3600 seconds.")
    return value


def title_keys(title):
    """The names a song goes by, for matching a plan's song to the library: "The Joy / Joy to the World"
    is "the joy" and "joy to the world", and "Angels (Glory To God)" is also "angels"."""
    keys = set()
    for part in [title] + title.split("/"):
        for name in (part, re.sub(r"\([^)]*\)", " ", part)):
            name = re.sub(r"[^\w\s]", " ", name.lower())
            name = " ".join(name.split())
            if name:
                keys.add(name)
    return keys


def countdown_end(to, now):
    """The epoch second today's H:MM falls on, in this computer's time zone. A time already
    gone today stays in the past, so the screens show 0:00."""
    hour, minute = (int(x) for x in to.split(":"))
    day = time.localtime(now)
    return time.mktime((day.tm_year, day.tm_mon, day.tm_mday, hour, minute, 0, 0, 0, -1))


# ---- the presenter ----
class Presenter:
    def __init__(self, folder, midi=None, clock=time.time):
        self.folder = Path(folder)
        self.media = self.folder / "media"
        self.media.mkdir(parents=True, exist_ok=True)
        self.midi, self.clock = midi, clock
        self.news = threading.Condition()
        self.rev = 1
        self.songs = {s["id"]: s for s in read_json(self.folder / "songs.json", {"songs": []})["songs"]}
        self.service = read_json(self.folder / "service.json", {"title": "", "items": []})
        saved = read_json(self.folder / "settings.json", {})
        self.settings = merge(DEFAULT_SETTINGS, saved)
        if not isinstance(saved.get("outputKey"), str) or len(saved["outputKey"]) < 20:
            self.settings["outputKey"] = secrets.token_urlsafe(18)
            write_json(self.folder / "settings.json", self.settings)
        self.live = {"itemId": None, "slide": None, "showing": False, "media": None, "black": False,
                     "message": "", "since": None, "take": 0,
                     "at": None, "until": None}
        self._bible_text = {}    # id -> the translation's verses, read when first needed
        self.bibles = self._bible_list()   # [{id, name, abbreviation}]
        self.heard = []          # passages named in the transcript lately, newest first
        self._cleared_text_theme = None
        self.cues_sent = []      # the last few cues, for the page
        self.midi_heard = None   # the last MIDI message heard, for learning
        if midi is not None:
            midi.listen(self.midi_in)
            try:
                midi.choose_input(self.settings["midi"]["input"])
            except Exception:
                pass   # the page says what MIDI can see

    @property
    def output_key(self):
        return self.settings["outputKey"]

    # -- saving --
    def _save_songs(self):
        write_json(self.folder / "songs.json", {"songs": sorted(self.songs.values(), key=lambda s: s["title"].lower())})

    def _save_service(self):
        write_json(self.folder / "service.json", self.service)

    def _replace_revision(self, original, revision):
        """Write first so a failed save preserves the previous item and playback cursor."""
        service = dict(self.service, items=[revision if old is original else old for old in self.service["items"]])
        write_json(self.folder / "service.json", service)
        self.service = service
        if self.live["itemId"] == original["id"]:
            self.live.update(slide=None, since=None, at=None)

    def _changed(self):
        if not self.live["showing"]:
            self.live.pop("tracks", None)
        self.rev += 1
        self.news.notify_all()

    # -- reading --
    def _item(self, item_id):
        return next((i for i in self.service["items"] if i["id"] == item_id), None)

    @staticmethod
    def _deck_version(item):
        # Follower stills also carry notes, but ProPresenter owns their slides.
        if item and "follows" in item:
            return None
        if item and item["type"] == "pictures" and item.get("pictures") and all("notes" in p for p in item["pictures"]):
            return item.get("deckVersion", "legacy")
        return None

    def _slides(self, item):
        """The slides of one playlist item, ready for the grid and the screens."""
        kind = item["type"]
        if kind == "song":
            song = self.songs.get(item["songId"])
            if song is None:
                return []
            shown = dict(song, order=item.get("order") or song.get("order", ""))
            music = item.get("music")
            if music:
                shown["key"] = song.get("key") or music["sourceKey"]
                shown["sections"] = [dict(s) for s in song["sections"]]
                for section in shown["sections"]:
                    chart = music["sections"].get(section["label"])
                    if chart and not section.get("chart") and INLINE.sub("", chart) == section["text"]:
                        section["borrowedKey"] = music["sourceKey"]
                        section["chart"] = chart
            try:
                slides = song_slides(shown, self.settings["linesPerSlide"])
            except PresenterError:
                # A song saved before a settings change can come out too long, or with an order that
                # no longer resolves. Show its first slides rather than make the whole service unreadable.
                try:
                    slides = song_slides(shown, self.settings["linesPerSlide"], most=None)[:SLIDES_MOST]
                except PresenterError:
                    slides = song_slides(dict(shown, order=""), self.settings["linesPerSlide"], most=None)[:SLIDES_MOST]
            if item.get("key"):
                for slide in slides:
                    slide["key"] = item["key"]
            if slides:
                slides[0]["footer"] = self._footer(song)
            return slides
        cues = item.get("cues") or {}
        if kind == "text":
            lower = item.get("style") == "lower"
            return [{"label": item.get("title") or "Text", "text": text, "color": "#3f6d5c" if lower else "#4b5b70",
                     "lower": lower, "cue": cues.get(str(n))}
                    for n, text in enumerate(item.get("slides", []))]
        if kind == "countdown":
            return [{"label": item.get("title") or "Countdown", "text": item.get("text", ""), "countdown": item["to"],
                     "then": item.get("then", "stay"), "color": "#7a5b2f", "cue": cues.get("0")}]
        if kind == "pictures":
            # PowerPoint pictures, and ProPresenter decks: a slide can be a picture, a video, words, or words over a picture
            slides = []
            for n, p in enumerate(item.get("pictures", [])):
                file = p.get("file")
                video = bool(file) and Path(file).suffix in VIDEOS
                slides.append({"label": p.get("title") or f"Slide {n + 1}", "text": p.get("text", ""), "notes": p.get("notes", ""),
                               "image": file if file and not video else None, "video": file if video else None, "loop": False,
                               "color": "#4b5b70", "cue": cues.get(str(n))})
            return slides
        if kind == "video":
            return [{"label": item.get("title") or "Video", "text": "", "video": item["file"], "loop": bool(item.get("loop")),
                     "color": "#4b5b70", "cue": cues.get("0")}]
        if kind == "bible":
            return self._bible_slides(item, cues)
        return []

    # -- Bible passages --
    def _bible_list(self):
        """The Bibles on this computer. A damaged list is made again from the Bibles' own files."""
        try:
            return read_json(self.folder / "bibles.json", {"bibles": []})["bibles"]
        except (PresenterError, KeyError, TypeError):
            files = sorted((self.folder / "bibles").glob("*.json"))
            return [{"id": f.stem, "name": text["name"], "abbreviation": text["abbreviation"]} for f in files if (text := self._bible(f.stem))]

    def _bible(self, bible_id):
        if bible_id not in self._bible_text:
            path = self.folder / "bibles" / f"{bible_id}.json"
            try:
                self._bible_text[bible_id] = read_json(path, None) if re.fullmatch(r"[0-9a-f]{12}", bible_id or "") else None
            except PresenterError:   # a damaged file: its passages are empty, the rest of the service goes on
                self._bible_text[bible_id] = None
        return self._bible_text[bible_id]

    def _bible_slides(self, item, cues):
        import bible
        try:
            ref = bible.parse_reference(item.get("ref", ""))
        except bible.BibleError:
            return []
        names = {b["id"]: b for b in self.bibles}
        editions = [(names[b]["abbreviation"], self._bible(b)) for b in item.get("bibles", [])[:2] if b in names]
        ref = bible.expand_joined((text for _, text in editions if text), ref)
        versions = [(name, {first: (last, said) for first, last, said in bible.passage(text, ref)})
                    for name, text in editions if text]
        numbers = sorted({v for _, words in versions for v in words})
        per = item.get("perSlide") or (1 if len(versions) > 1 else 2)
        footer = bible.reference_text(ref) + " · " + " / ".join(name for name, _ in versions)
        slides = []
        # Joined verse ranges are indivisible. Merge overlapping ranges across
        # translations before grouping into slides, so both columns cover the
        # same passage even when one edition numbers verses differently.
        groups = []
        end = -1
        for v in numbers:
            last = max(words[v][0] for _, words in versions if v in words)
            if groups and v <= end:
                groups[-1].append(v)
                end = max(end, last)
            else:
                groups.append([v])
                end = last
        for n, start in enumerate(range(0, len(groups), per)):
            chunk = [v for group in groups[start:start + per] for v in group]
            label = bible.reference_text(dict(ref, verse=chunk[0], to=max(words[v][0] for _, words in versions for v in chunk if v in words)))
            texts = [(name, " ".join((f"{v} " if words[v][0] == v else f"{v}-{words[v][0]} ") + words[v][1] for v in chunk if v in words))
                     for name, words in versions]
            texts = [(name, text) for name, text in texts if text]   # translations do not all have the same verses
            slide = {"label": label, "text": texts[0][1], "color": "#7c6a3c", "footer": footer, "cue": cues.get(str(n))}
            if len(versions) > 1:   # one alone keeps its name
                slide["parallel"] = [{"name": name, "text": text} for name, text in texts]
            slides.append(slide)
        return slides[:SLIDES_MOST]

    def import_bible(self, name, data):
        """A translation file into this computer's Bibles. Returns its id."""
        import bible
        try:
            translation = bible.read_bible(name, data)
        except bible.BibleError as error:
            raise PresenterError(str(error)) from None
        with self.news:
            if len(self.bibles) >= 12:
                raise PresenterError("This computer holds up to 12 Bibles. Remove one first.")
            bible_id, short, n = new_id(), translation["abbreviation"], 2
            while translation["abbreviation"] in {b["abbreviation"] for b in self.bibles}:   # the screens tell them apart by it
                translation["abbreviation"], n = f"{short}{n}", n + 1
            write_json(self.folder / "bibles" / f"{bible_id}.json", translation)
            self.bibles.append({"id": bible_id, "name": translation["name"], "abbreviation": translation["abbreviation"]})
            write_json(self.folder / "bibles.json", {"bibles": self.bibles})
            self._bible_text[bible_id] = translation
            self._changed()
        return bible_id

    def hear(self, line):
        """A line of transcript: any passage it names is offered on the operator's page. Nothing goes on a screen."""
        import bible
        found = bible.find_spoken(line)
        if not found:
            return []
        with self.news:
            here = [text for text in (self._bible(b["id"]) for b in self.bibles) if text]
            added = {item.get("ref") for item in self.service["items"]}
            found = [ref for ref in found if ref["ref"] not in added and (not here or any(bible.passage(text, ref) for text in here))]
            if not found:
                return []
            now = self.clock()
            for ref in found:
                self.heard = [h for h in self.heard if h["ref"] != ref["ref"]]
                self.heard.insert(0, {"ref": ref["ref"], "heard": ref["heard"][:120], "at": now})
            self.heard = self.heard[:6]
            self._changed()
        return [r["ref"] for r in found]

    def _footer(self, song):
        parts = [song["title"]]
        if song.get("author"):
            parts.append(song["author"])
        line = " · ".join(parts)
        rest = []
        if song.get("copyright"):
            rest.append("© " + song["copyright"])
        if song.get("ccli"):
            rest.append("CCLI Song #" + song["ccli"])
        if self.settings.get("ccliLicense"):
            rest.append("CCLI License #" + self.settings["ccliLicense"])
        return line + (" — " + " · ".join(rest) if rest else "")

    def state(self):
        """Everything the operator's page shows."""
        with self.news:
            items = []
            for item in self.service["items"]:
                entry = dict(item, slides=self._slides(item))
                version = self._deck_version(item)
                if version:
                    entry["deckVersion"] = version
                else:
                    entry.pop("deckVersion", None)
                if item["type"] == "text":
                    entry["textVersion"] = item.get("textVersion", "legacy")
                if item["type"] == "song":
                    song = self.songs.get(item["songId"])
                    entry["title"] = song["title"] if song else "(song removed from the library)"
                    entry["missing"] = song is None
                    if song:
                        entry["song"] = {"key": song.get("key") or (item.get("music") or {}).get("sourceKey", ""),
                                         "order": song.get("order", ""), "arrangements": song.get("arrangements") or {},
                                         "look": song.get("look", ""), "lines": song.get("lines", 0),
                                         "sections": [{"label": x["label"], "short": short_of(x["label"]), "color": color_of(x["label"])}
                                                      for x in song["sections"]]}
                items.append(entry)
            return {
                "rev": self.rev, "dropped": [],
                "library": [{"id": s["id"], "title": s["title"], "author": s.get("author", ""), "ccli": s.get("ccli", ""), "look": s.get("look", "")}
                            for s in sorted(self.songs.values(), key=lambda s: s["title"].lower())],
                "service": {"title": self.service.get("title", ""), "items": items},
                "live": dict(self.live),
                "settings": {k: v for k, v in self.settings.items() if k != "outputKey"},
                "textLooks": self._text_looks(),
                "outputKey": self.output_key,
                "midi": self._midi_state(),
                "planningCenter": self._pco_ready(),
                "bibles": [dict(b) for b in self.bibles],
                "heard": [dict(h) for h in self.heard],
            }

    def _pco_ready(self):
        """Whether this computer has a Planning Center token. Only yes or no reaches the page."""
        try:
            import pco
            return pco.credentials(self.folder) is not None
        except Exception:
            return False

    def _midi_state(self):
        midi = self.midi
        state = {"available": False, "outputs": [], "inputs": [], "sent": list(self.cues_sent[-8:]), "heard": self.midi_heard}
        if midi is None:
            state["why"] = "MIDI is not available on this computer."
            return state
        try:
            state.update(available=True, outputs=midi.outputs(), inputs=midi.inputs(), why=midi.problem())
        except Exception as error:  # a MIDI driver fault never takes the page down
            state["why"] = f"MIDI could not be read: {error}"
        return state

    def song(self, song_id):
        with self.news:
            song = self.songs.get(song_id)
            if song is None:
                raise PresenterError("That song is not in the library.")
            return dict(song, text=song_text(song))

    def preview(self, text):
        """The slides a song's words make, for the song editor's preview as the words are typed. Saves nothing."""
        if not isinstance(text, str):
            raise PresenterError("Send the song's words.")
        try:
            song = check_song(finish(parse_song(text)))
            with self.news:
                lines = self.settings["linesPerSlide"]
            slides = song_slides(song, lines, most=None)
        except PresenterError as error:
            return {"error": str(error), "slides": []}
        problem = f"A song can have up to {SLIDES_MOST} slides." if len(slides) > SLIDES_MOST else ""
        return {"error": problem, "title": song["title"], "order": song["order"],
                "slides": [{"label": x["label"], "text": x["text"], "color": x["color"], "part": x["part"]} for x in slides[:SLIDES_MOST]]}

    def snapshot(self):
        """What the screens show: the live slide, the next one, and how they look."""
        live = self.live
        item = self._item(live["itemId"]) if live["itemId"] else None
        slides = self._slides(item) if item else []
        slide = slides[live["slide"]] if item and live["slide"] is not None and live["slide"] < len(slides) else None
        upcoming = self._step(1)
        next_slide = None
        if upcoming:
            next_item = self._item(upcoming[0])
            next_slides = self._slides(next_item) if next_item else []
            if upcoming[1] < len(next_slides):
                n = next_slides[upcoming[1]]
                next_slide = {"label": n["label"], "text": n["text"], "image": n.get("image"),
                              "item": None if upcoming[0] == live["itemId"] else self._title(next_item)}
                next_slide.update({k: n[k] for k in ("key", "sourceKey", "chart") if k in n})
        shown = None
        if slide and live["showing"] and not live["black"]:
            shown = {k: slide.get(k) for k in ("label", "text", "image", "video", "loop", "footer", "lower", "parallel")}
            if slide.get("countdown"):
                shown["until"] = live.get("until")
        background = None
        if not live["black"]:
            background = live["media"] or (self.settings["theme"].get("backgroundMedia") or None)
        return {
            "rev": self.rev, "black": live["black"], "slide": shown, "next": next_slide,
            "current": {"label": slide["label"], "text": slide["text"], "image": slide.get("image"),
                        **{k: slide[k] for k in ("key", "sourceKey", "chart") if k in slide}} if slide else None,
            "item": self._title(item) if item else "", "message": live["message"], "since": live["since"], "take": live.get("take", 0),
            "background": background, "theme": self._theme_for(item), "lyrics": self.settings["lyrics"],
            "notes": slide.get("notes", "") if slide else "",
            "until": live.get("until") if slide and slide.get("countdown") else None, "now": self.clock(),
        }

    def _text_looks(self):
        custom = self.settings.get("looks", [])
        names = {look["name"] for look in custom}
        return custom + [look for look in TEXT_LOOKS if look["name"] not in names]

    def _check_text_look(self, name):
        if name != "" and not any(look["name"] == name for look in self._text_looks()):
            raise PresenterError("That text theme is unavailable. Choose another theme.")
        return name

    def _theme_for(self, item):
        """Layer the song or text item's chosen look over the service theme."""
        theme = self.settings["theme"]
        if item and item["type"] == "song":
            source = self.songs.get(item["songId"]) or {}
            looks = self.settings.get("looks", [])
        elif item and item["type"] == "text":
            if not self.live["showing"]:
                return self._cleared_text_theme or theme
            source, looks = item, self._text_looks()
        else:
            return theme
        for look in looks:
            if look["name"] == source.get("look"):
                return dict(theme, **{k: v for k, v in look.items() if k != "name"})
        return theme

    def _title(self, item):
        if item is None:
            return ""
        if item["type"] == "song":
            song = self.songs.get(item["songId"])
            return song["title"] if song else ""
        return item.get("title", "")

    def wait(self, since, most=WAIT_MOST):
        """The screens' snapshot once it is newer than since, or after most seconds."""
        deadline = time.monotonic() + most
        with self.news:
            while self.rev == since:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.news.wait(left)
            return self.snapshot()

    # -- changing --
    def change(self, asked):
        if not isinstance(asked, dict) or not isinstance(asked.get("command"), str):
            raise PresenterError("Choose a presenter action.")
        command = asked["command"]
        handler = COMMANDS.get(command)
        if handler is None:
            raise PresenterError("There is no such presenter action.")
        cues = []
        with self.news:
            handler(self, asked, cues)
            self._changed()
        for cue in cues:
            self._send_cue(cue)
        return dict(self.state(), made=asked.get("_id"), dropped=asked.get("_dropped") or [])

    def _send_cue(self, cue):
        entry = dict(cue, at=time.strftime("%H:%M:%S", time.localtime(self.clock())))
        midi = self.midi
        if midi is None:
            entry["error"] = "MIDI is not available on this computer."
        else:
            try:
                midi.send(self.settings["midi"].get("output", ""), cue["channel"], cue["note"], cue["velocity"])
            except Exception as error:
                entry["error"] = str(error)
        with self.news:
            self.cues_sent = (self.cues_sent + [entry])[-20:]
            self._changed()

    def _go(self, item_id, slide, cues):
        item = self._item(item_id)
        if item is None:
            raise PresenterError("That item is no longer in the service.")
        slides = self._slides(item)
        if type(slide) is not int or not 0 <= slide < len(slides):
            raise PresenterError("That slide is no longer in the item.")
        # MIDI delivery can increment rev again after the take. Remember its actual
        # starting revision rather than inferring it from the number of sent cues.
        self._manual_from = self.rev if self.live["showing"] and self.live["itemId"] == item_id else None
        self.live.pop("tracks", None)
        entering = item_id != self.live["itemId"]
        if entering or self.live["since"] is None:
            self.live["since"] = self.clock()
        chosen = slides[slide]
        self._cleared_text_theme = None
        now = self.clock()
        self.live.update(itemId=item_id, slide=slide, showing=True, black=False, take=self.live.get("take", 0) + 1, at=now,
                         until=countdown_end(chosen["countdown"], now) if chosen.get("countdown") else None)
        if chosen.get("video") or chosen.get("image"):
            self.live["media"] = None   # a picture or video slide fills the screen itself
        if (entering or slide == 0) and item.get("cue"):
            cues.append(item["cue"])
        if chosen.get("cue"):
            cues.append(chosen["cue"])

    def _step(self, by):
        """(item id, slide) one slide on from what is live, across items; None at either end."""
        items = [i for i in self.service["items"] if self._slides(i)]
        if not items:
            return None
        live = self.live
        place = next((n for n, i in enumerate(items) if i["id"] == live["itemId"]), None)
        if place is None:
            return (items[0]["id"], 0) if by > 0 else None
        if live["slide"] is None:
            # A cleared revision has no current slide. Resume at its first slide.
            if self._deck_version(items[place]) is None and items[place]["type"] not in ("text", "song"):
                return (items[0]["id"], 0) if by > 0 else None
            slide = 0 if by > 0 else -1
        else:
            slide = live["slide"] + by
        if 0 <= slide < len(self._slides(items[place])):
            return items[place]["id"], slide
        place += 1 if by > 0 else -1
        if not 0 <= place < len(items):
            return None
        return items[place]["id"], 0 if by > 0 else len(self._slides(items[place])) - 1

    def tick(self):
        """Move on when a timed slide's time is up: an announcement loop, or a countdown set to go
        to the next slide at zero. The spine calls this a few times a second."""
        cues = []
        with self.news:
            live = self.live
            item = self._item(live["itemId"]) if live["itemId"] and live["showing"] and not live["black"] else None
            if item is None or live["slide"] is None or live["at"] is None:
                return False
            now = self.clock()
            slides = self._slides(item)
            if live["slide"] >= len(slides):
                return False
            slide, target = slides[live["slide"]], None
            if slide.get("countdown"):
                if slide.get("then") == "next" and live.get("until") is not None and now >= live["until"]:
                    target = self._step(1)
                    if target is None:
                        live["at"] = None   # nothing after it: stay at 0:00 and stop asking
            elif item.get("advance") and now - live["at"] >= item["advance"]:
                if live["slide"] + 1 < len(slides):
                    target = (item["id"], live["slide"] + 1)
                elif item.get("loop") and len(slides) > 1:
                    target = (item["id"], 0)
                else:
                    live["at"] = None       # the last slide stays up
            if target is None:
                return False
            self._go(*target, cues)
            self._changed()
        for cue in cues:
            self._send_cue(cue)
        return True

    def start_timer(self, every=0.25):
        """Run tick() on a background thread for as long as the spine runs."""
        def run():
            while True:
                time.sleep(every)
                try:
                    self.tick()
                except Exception:
                    pass   # a timed slide never takes the spine down
        threading.Thread(target=run, name="presenter-timer", daemon=True).start()

    def midi_in(self, status, data1, data2):
        """A MIDI message from the input chosen in settings (the Tracks laptop, a controller)."""
        kind, channel = status & 0xF0, (status & 0x0F) + 1
        if kind not in (0x90, 0x80, 0xB0, 0xC0):
            return
        heard = {"type": {0x90: "note", 0x80: "note-off", 0xB0: "control", 0xC0: "program"}[kind], "channel": channel,
                 "number": data1, "value": data2, "at": time.strftime("%H:%M:%S", time.localtime(self.clock()))}
        if kind == 0x90 and data2 == 0:
            heard["type"] = "note-off"
        cues = []
        with self.news:
            self.midi_heard = heard
            setting = self.settings["midi"]
            try:
                acted = self._act_on_midi(heard, setting, cues)
            except PresenterError as error:
                heard["error"] = str(error)
                acted = None
            heard["did"] = acted
            self._changed()
        for cue in cues:
            self._send_cue(cue)

    def _act_on_midi(self, heard, setting, cues):
        if heard["type"] not in ("note", "program"):
            return None
        for mapping in setting.get("map", []):
            if mapping["channel"] in (0, heard["channel"]) and mapping["note"] == heard["number"] and heard["type"] == "note":
                command = mapping["command"]
                if command in ("next", "back"):
                    step = self._step(1 if command == "next" else -1)
                    if step:
                        self._go(*step, cues)
                else:
                    self._clear({"clear": "all", "clear-slide": "slide", "clear-media": "media"}[command])
                return command
        if setting.get("inputMode") != "index" or setting.get("inputChannel", 0) not in (0, heard["channel"]):
            return None
        number = heard["number"] if setting.get("slideFrom", "note") == "note" or heard["type"] == "program" else heard["value"]
        slide = number - int(setting.get("base", 0))
        item_id = self.live["itemId"] or next((i["id"] for i in self.service["items"] if self._slides(i)), None)
        if item_id is None:
            return None
        self._go(item_id, slide, cues)
        return f"slide {slide + 1}"

    def _clear(self, layer):
        if layer == "all":
            self._cleared_text_theme = None
            self.live.update(showing=False, media=None, black=True)
        elif layer == "slide":
            # Hide the words, retaining the actual background even if the item is edited.
            item = self._item(self.live["itemId"])
            if self.live["showing"] and item and item["type"] == "text":
                self._cleared_text_theme = dict(self._theme_for(item))
            self.live["showing"] = False
        elif layer == "media":
            self.live["media"] = None
            item = self._item(self.live["itemId"]) if self.live["itemId"] else None
            slides = self._slides(item) if item else []
            slide = self.live["slide"]
            if slide is not None and slide < len(slides) and (slides[slide].get("image") or slides[slide].get("video")):
                self.live["showing"] = False
        else:
            raise PresenterError("Clear all, the slide or the media.")
        self.live.pop("tracks", None)

    # -- importing --
    def import_song(self, name, data):
        if len(data) > SONG_FILE_MOST:
            raise PresenterError("That song file is too big.")
        if (name or "").lower().endswith(".probundle") or data[:4] == b"PK\x03\x04" and (name or "").lower().endswith(".pro"):
            import propresenter
            return self._keep_song(check_song(propresenter.read_bundle(data, Path(name).name)))
        if (name or "").lower().endswith(".pro") and not data.lstrip()[:1] in (b"{", b"<"):
            import propresenter
            return self._keep_song(check_song(propresenter.read_pro(data, Path(name).name)))
        # UTF-16 only with its byte-order mark: without one, Windows-1252 bytes can decode as UTF-16 too
        tries = ("utf-16",) if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252", "latin-1")
        for encoding in tries:
            try:
                text = data.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise PresenterError("That song file's letters could not be read.")
        import songformats
        try:
            if songformats.looks_like_openlyrics(text):
                return self._keep_song(check_song(songformats.read_openlyrics(text, name)))
            if songformats.looks_like_songbeamer(text):
                raise PresenterError("That is a SongBeamer file, which SHOWTIME does not read yet. Export the song as OpenLyrics or text.")
            if (name or "").lower().endswith((".sng", ".songpro")) or songformats.looks_like_songpro(text):
                return self._keep_song(check_song(songformats.read_songpro(text, name)))
        except songformats.SongFormatError as error:
            raise PresenterError(str(error)) from None
        song = finish(parse_song(text, name))
        song["source"] = text
        return self._keep_song(check_song(song))

    def _keep_song(self, song):
        song_slides(song, self.settings["linesPerSlide"])
        with self.news:
            if len(self.songs) >= LIBRARY_MOST:
                raise PresenterError(f"The library holds up to {LIBRARY_MOST} songs.")
            song["id"] = new_id()
            self.songs[song["id"]] = song
            self._save_songs()
            self._changed()
        return song["id"]

    def import_media(self, name, stream, length):
        """Keep a picture or a video from a stream of length bytes. Returns its file name."""
        suffix = Path(name or "").suffix.lower()
        if suffix not in PICTURES and suffix not in VIDEOS:
            raise PresenterError("Choose a picture (.jpg, .png, .gif, .webp) or a video (.mp4, .mov, .m4v, .webm).")
        if not 0 < length <= MEDIA_MOST:
            raise PresenterError("A picture or video can be up to 2 GB.")
        digest = hashlib.sha256()
        handle, temporary = tempfile.mkstemp(dir=self.media, prefix=".upload-", suffix=suffix)
        try:
            with os.fdopen(handle, "wb") as out:
                left = length
                while left:
                    chunk = stream.read(min(left, 1024 * 1024))
                    if not chunk:
                        raise PresenterError("The upload stopped before the end.")
                    digest.update(chunk)
                    out.write(chunk)
                    left -= len(chunk)
            final = digest.hexdigest()[:24] + suffix
            os.replace(temporary, self.media / final)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
        return final

    def import_deck(self, name, stream, length):
        """A ProPresenter presentation (.pro) or bundle (.probundle) into the service as one item:
        each slide with its words, its picture or video (from the bundle) and its MIDI cue."""
        import propresenter
        if not 0 < length <= MEDIA_MOST:
            raise PresenterError("A ProPresenter file can be up to 2 GB.")
        with tempfile.TemporaryFile(dir=self.media, prefix=".import-") as held:
            left = length
            while left:
                chunk = stream.read(min(left, 1024 * 1024))
                if not chunk:
                    raise PresenterError("The upload stopped before the end.")
                held.write(chunk)
                left -= len(chunk)
            held.seek(0)
            if held.read(4) == b"PK\x03\x04":
                entries = propresenter.bundle_entries(held)
                data, inner = propresenter.bundle_presentation(entries)
            else:
                if length > propresenter.PRO_MOST:
                    raise PresenterError("That presentation is too big.")
                held.seek(0)
                data, inner, entries = held.read(), name, {}
            deck = propresenter.read_deck(data, Path(inner).name)
            if len(deck["slides"]) > SLIDES_MOST:
                raise PresenterError(f"An item can have up to {SLIDES_MOST} slides.")
            kept, pictures, cues, missing = {}, [], {}, 0
            for n, slide in enumerate(deck["slides"]):
                file = slide["file"]
                suffix = Path(file or "").suffix.lower()
                if file and file not in kept:
                    found = entries.get(file)
                    if found and (suffix in PICTURES or suffix in VIDEOS) and found[0] <= MEDIA_MOST:
                        kept[file] = self.keep_picture(found[1](), ".jpg" if suffix == ".jpeg" else suffix)
                    else:
                        kept[file] = None
                        missing += 1
                pictures.append({"file": kept.get(file) if file else None, "title": slide["title"], "text": slide["text"][:5000]})
                if slide["cue"]:
                    cues[str(n)] = check_cue(slide["cue"])
        title = (deck["title"] or Path(name or "").stem or "ProPresenter")[:120]
        made = self.add_item({"type": "pictures", "title": title, "pictures": pictures, "cues": cues})
        return made, missing

    def import_plan(self, plan):
        """Make Planning Center's plan the service: its songs (from the library when a song with the same
        CCLI number or title is there, otherwise new from the plan's lyrics, in the plan's order), and
        each other item as an empty slot with the plan's title, to fill or replace. Headers are left out.
        Returns what happened, for the operator."""
        made = {"songs": 0, "new": 0, "slots": 0, "nolyrics": []}
        with self.news:
            items = []
            for entry in plan["items"][:SERVICE_MOST]:
                if entry["type"] == "header":
                    continue
                if entry["type"] != "song":
                    items.append({"type": "text", "title": entry["title"], "slides": [], "cues": {}, "style": "full", "id": new_id()})
                    made["slots"] += 1
                    continue
                info = entry["song"]
                song = next((s for s in self.songs.values() if info["ccli"] and s.get("ccli") == info["ccli"]), None) or \
                    next((s for s in self.songs.values() if title_keys(s["title"]) & title_keys(info["title"])), None)
                if song is None and entry.get("lyrics", "").strip():
                    try:
                        parsed = finish(parse_song(entry["lyrics"], info["title"]))   # the title is metadata, never a slide
                        parsed.update(title=info["title"], author=info["author"] or parsed.get("author", ""),
                                      copyright=info["copyright"] or parsed.get("copyright", ""), ccli=info["ccli"] or parsed.get("ccli", ""))
                        song = check_song(parsed)
                        song_slides(song, self.settings["linesPerSlide"])
                    except PresenterError:
                        song = None
                    if song is not None:
                        if len(self.songs) >= LIBRARY_MOST:
                            raise PresenterError(f"The library holds up to {LIBRARY_MOST} songs.")
                        song["id"] = new_id()
                        self.songs[song["id"]] = song
                        made["new"] += 1
                if song is None:
                    items.append({"type": "text", "title": info["title"], "slides": [], "cues": {}, "style": "full", "id": new_id()})
                    made["nolyrics"].append(info["title"])
                    continue
                order = ", ".join(entry.get("sequence") or [])
                try:
                    if order:
                        resolve_order(dict(song, order=order))
                except PresenterError:
                    order = ""
                items.append({"type": "song", "songId": song["id"], "order": order, "id": new_id()})
                music = plan_music(entry, song)
                if music:
                    items[-1]["music"] = music
                if MUSIC_KEY.fullmatch(entry.get("key") or ""):
                    items[-1]["key"] = entry["key"]
                made["songs"] += 1
            self._save_songs()
            self.service = {"title": plan.get("title", "")[:200], "items": items}
            self.live.update(itemId=None, slide=None, showing=False, media=None, black=True, since=None, at=None, until=None)
            self._save_service()
            self._changed()
        return made

    def keep_picture(self, data, suffix=".jpg"):
        name = hashlib.sha256(data).hexdigest()[:24] + suffix
        path = self.media / name
        if not path.exists():
            handle, temporary = tempfile.mkstemp(dir=self.media, prefix=".upload-", suffix=suffix)
            with os.fdopen(handle, "wb") as out:
                out.write(data)
            os.replace(temporary, path)
        return name

    def replace_powerpoint(self, item_id, version, pictures):
        """Recheck after rendering. A different operator could have taken or revised the deck."""
        with self.news:
            item = self._item(item_id)
            if not version or self._deck_version(item) != version:
                raise PresenterError("The PowerPoint changed or was removed. Reopen it and try again.")
            if self.live["itemId"] == item_id and self.live["showing"]:
                raise PresenterError("Clear the screen or show another item before updating this PowerPoint.")
            if item.get("cues"):
                raise PresenterError("Remove the slide cues before updating, then assign them to the revised slides.")
            self._replace_revision(item, dict(item, pictures=pictures, deckVersion=new_id()))
            self._changed()
            return item_id

    def add_item(self, item, place=None):
        with self.news:
            if len(self.service["items"]) >= SERVICE_MOST:
                raise PresenterError(f"A service holds up to {SERVICE_MOST} items.")
            item["id"] = new_id()
            items = self.service["items"]
            items.insert(len(items) if place is None else max(0, min(place, len(items))), item)
            self._save_service()
            self._changed()
            return item["id"]

    def media_file(self, name):
        if not isinstance(name, str) or not MEDIA_NAME.fullmatch(name):
            return None
        path = self.media / name
        return path if path.is_file() else None


def merge(base, saved):
    out = {}
    for key, value in base.items():
        if isinstance(value, dict):
            out[key] = merge(value, saved.get(key) if isinstance(saved.get(key), dict) else {})
        else:
            out[key] = saved.get(key, value) if type(saved.get(key, value)) is type(value) or (
                isinstance(value, float) and isinstance(saved.get(key), int)) else value
    for key, value in saved.items():
        if key not in out:
            out[key] = value
    return out


# ---- the actions ----
def _need_id(asked, key="id"):
    value = asked.get(key)
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise PresenterError("Choose an item.")
    return value


def do_song_save(self, asked, cues):
    song = asked.get("song")
    fresh = None
    if isinstance(song, dict) and isinstance(song.get("text"), str):
        text = song["text"]
        song = dict(finish(parse_song(text)), id=song.get("id"))   # a broken block is refused here, before any write
        fresh = text if is_chordpro(text) else None
    old = self.songs.get(song.get("id")) if isinstance(song, dict) and isinstance(song.get("id"), str) else None
    if isinstance(song, dict):
        # Where a song's source comes from: a song that exists keeps the one it was given, exactly,
        # whatever the new words are; a song newly made from text recognised as ChordPro takes the
        # submitted text as its source, as a file import's is. What a page itself sends as "source"
        # is never trusted. A tab block in the words of a song that already exists would be stripped
        # out with nothing to hold it, so that save is refused outright — not checked against the old
        # source, which cannot show where the block would sit or that it is the same tab.
        song = dict(song)
        song.pop("source", None)
        if old:
            if fresh is not None and has_tab_block(text):
                raise PresenterError("The words you saved hold a tab block, which the song's words never keep. "
                                     "Nothing was changed: import the file to keep its tab, or take the tab out of the words.")
            if old.get("source") is not None:
                song["source"] = old["source"]
        elif fresh is not None:
            song["source"] = fresh
    if old and isinstance(song.get("sections"), list):
        # the words editor shows only each section's first cue; keep the cues on its later slides,
        # each following its words if the edit moved them (to the first slide, it becomes the section's cue)
        before = {s["label"].lower(): s for s in old["sections"] if s.get("cues")}
        old_per = lines_per(old, self.settings["linesPerSlide"])
        new_per = lines_per(song, self.settings["linesPerSlide"]) if isinstance(song.get("lines", 0), int) else old_per
        for section in song["sections"]:
            if isinstance(section, dict) and "cues" not in section and isinstance(section.get("label"), str) \
                    and isinstance(section.get("text"), str):
                was = before.get(tidy_label(section["label"]).lower())
                if was:
                    moved = move_cues(was["cues"], slide_texts(was["text"], old_per), slide_texts(section["text"], new_per))
                    first = moved.pop("0", None)
                    if first and not section.get("cue"):
                        section["cue"] = first
                    if moved:
                        section["cues"] = moved
    if old and isinstance(song, dict):
        # the words editor does not show the saved arrangements or the look; keep them. An arrangement
        # that names a section the edit took away is dropped, and the page is told which.
        song = dict(song)
        song.setdefault("look", old.get("look", ""))
        if "arrangements" not in song:
            kept, dropped = {}, []
            for name, order in (old.get("arrangements") or {}).items():
                try:
                    resolve_order(dict(song, order=order))
                    kept[name] = order
                except (PresenterError, KeyError, TypeError):
                    dropped.append(name)
            song["arrangements"] = kept
            asked["_dropped"] = dropped
    made = check_song(song)
    song_slides(made, self.settings["linesPerSlide"])
    song_id = song.get("id")
    if song_id is not None:
        song_id = _need_id({"id": song_id})
        if song_id not in self.songs:
            raise PresenterError("That song is no longer in the library.")
    else:
        if len(self.songs) >= LIBRARY_MOST:
            raise PresenterError(f"The library holds up to {LIBRARY_MOST} songs.")
        song_id = new_id()
    made["id"] = song_id
    self.songs[song_id] = made
    self._save_songs()
    asked["_id"] = song_id


def _song_for(self, asked):
    song = self.songs.get(_need_id(asked, "songId"))
    if song is None:
        raise PresenterError("That song is no longer in the library.")
    return song


def _keep_edited(self, song, made):
    """Check an edited copy of a song and keep it in the library."""
    made = check_song(made)
    song_slides(made, self.settings["linesPerSlide"])
    made["id"] = song["id"]
    self.songs[song["id"]] = made
    self._save_songs()


def do_song_set(self, asked, cues):
    """Change one of a song's settings: its own order (used by every service that does not choose
    another), its lines per slide, or its look."""
    song = _song_for(self, asked)
    made = dict(song)
    if "order" in asked:
        if not isinstance(asked["order"], str):
            raise PresenterError("Send the order of the sections.")
        made["order"] = asked["order"]
    if "lines" in asked:
        made["lines"] = asked["lines"]
        if type(asked["lines"]) is int and -1 <= asked["lines"] <= 12:
            old_per, new_per = lines_per(song, self.settings["linesPerSlide"]), lines_per(made, self.settings["linesPerSlide"])
            made["sections"] = [dict(x) for x in song["sections"]]
            for section in made["sections"]:
                recut_cues(section, old_per, new_per)
    if "look" in asked:
        if asked["look"] and not any(x["name"] == asked["look"] for x in self.settings.get("looks", [])):
            raise PresenterError("There is no look with that name. Save it in Settings first.")
        made["look"] = asked["look"]
    _keep_edited(self, song, made)


def do_arrangement_save(self, asked, cues):
    """Keep an order of a song's sections under a name, to choose in any service."""
    song = _song_for(self, asked)
    arrangements = dict(song.get("arrangements") or {})
    name = check_arrangement_name(asked.get("name"))
    if name not in arrangements and len(arrangements) >= ARRANGEMENTS_MOST:
        raise PresenterError(f"A song keeps up to {ARRANGEMENTS_MOST} arrangements.")
    arrangements[name] = asked.get("order")
    _keep_edited(self, song, dict(song, arrangements=arrangements))
    if isinstance(asked.get("itemId"), str):
        item = self._item(asked["itemId"])
        if item and item["type"] == "song" and item["songId"] == song["id"]:
            item.update(order=arrangements[name].strip(), arrangement=name)
            self._save_service()


def do_arrangement_delete(self, asked, cues):
    song = _song_for(self, asked)
    name = check_arrangement_name(asked.get("name"))
    arrangements = dict(song.get("arrangements") or {})
    if arrangements.pop(name, None) is None:
        raise PresenterError(f'The song has no arrangement called "{name}".')
    _keep_edited(self, song, dict(song, arrangements=arrangements))
    for item in self.service["items"]:
        if item["type"] == "song" and item["songId"] == song["id"] and item.get("arrangement") == name:
            item.pop("arrangement")   # the service keeps the order it had
    self._save_service()


def _edit_slide(self, asked, change):
    """Edit one slide of a song. The change lands in the section's words, so every place the
    section is sung, in this service and every later one, shows it."""
    song = _song_for(self, asked)
    index = asked.get("section")
    if type(index) is not int or not 0 <= index < len(song["sections"]):
        raise PresenterError("That section is no longer in the song. Choose the slide again.")
    per = lines_per(song, self.settings["linesPerSlide"])
    sections = [dict(x) for x in song["sections"]]
    section = sections[index]
    before = slide_texts(section["text"], per)
    separate_music(section, edit_section(section.get("chart", section["text"]), per, asked.get("piece"), change))
    if section.get("cues") or section.get("cue"):
        # the first slide's cue is the section's own; every cue follows its words, the first slide included
        cues = dict(section.get("cues") or {})
        if section.get("cue"):
            cues["0"] = section["cue"]
        moved = move_cues(cues, before, slide_texts(section["text"], per))
        section["cue"] = moved.pop("0", None)
        section.pop("cues", None)
        if moved:
            section["cues"] = moved
    _keep_edited(self, song, dict(song, sections=sections))


def slide_texts(text, per):
    chunks, cut = section_pieces(text, per)
    return ["\n".join(chunks[at][a:b]) for at, a, b in cut]


def recut_cues(section, old_per, new_per):
    """A section's cues when its lines per slide changes: each cue stays with the line its slide
    started on, on whichever new slide holds that line."""
    cues = dict(section.get("cues") or {})
    if not cues or old_per == new_per:
        return
    _, old_cut = section_pieces(section["text"], old_per)
    _, new_cut = section_pieces(section["text"], new_per)
    moved = {}
    for key, cue in sorted(cues.items(), key=lambda kv: int(kv[0])):
        n = int(key)
        if n >= len(old_cut):
            continue
        at, a, _ = old_cut[n]
        place = next((i for i, (c, x, y) in enumerate(new_cut) if c == at and x <= a < max(y, x + 1)), None)
        if place is None or str(place) in moved:
            continue
        if place == 0:
            if not section.get("cue"):
                section["cue"] = cue
            continue
        moved[str(place)] = cue
    section.pop("cues", None)
    if moved:
        section["cues"] = moved


def move_cues(cues, before, after):
    """Cues follow their slide when an edit moves it: each goes to the slide with the same words.
    A cue whose slide's words changed stays at its number, if that slide is still there and free."""
    moved, used, left = {}, set(), []
    for key, cue in sorted(cues.items(), key=lambda kv: int(kv[0])):
        n = int(key)
        words = before[n] if n < len(before) else None
        found = [i for i, w in enumerate(after) if w == words and i not in used]
        if found:
            place = min(found, key=lambda i: abs(i - n))
            moved[str(place)] = cue
            used.add(place)
        else:
            left.append((n, cue))
    for n, cue in left:
        if n < len(after) and n not in used:
            moved[str(n)] = cue
            used.add(n)
    return moved


def do_slide_edit(self, asked, cues):
    text = asked.get("text")
    if not isinstance(text, str) or len(text) > 5000:
        raise PresenterError("Send the slide's words.")
    new = [r.rstrip() for r in text.replace("\r\n", "\n").strip("\n").split("\n")]

    def change(chunks, where):
        at, a, b = where
        chunks[at][a:b] = new   # a blank line in the new words starts another slide
    _edit_slide(self, asked, change)


def do_slide_split(self, asked, cues):
    line = asked.get("line")

    def change(chunks, where):
        at, a, b = where
        if type(line) is not int or not 0 < line < b - a:
            raise PresenterError("Choose a line inside the slide to split it before.")
        rows = chunks[at]
        chunks[at:at + 1] = [rows[:a + line], rows[a + line:]]
    _edit_slide(self, asked, change)


def do_slide_merge(self, asked, cues):
    """Put a slide and the next one in its section together: the blank line between them goes. The
    joined words are cut again by the song's lines per slide, so a Split is undone the way it was made."""
    song = self.songs.get(asked.get("songId")) if isinstance(asked.get("songId"), str) else None
    per = lines_per(song, self.settings["linesPerSlide"]) if song else 0

    def change(chunks, where):
        at, a, b = where
        if b < len(chunks[at]):
            raise PresenterError(f"This slide and the next are one block of words, cut at {per} lines a slide. Set the song's lines per slide higher, or to as written, to show more on a slide.")
        if at + 1 >= len(chunks):
            raise PresenterError("This is the last slide of its section, so there is nothing after it in the section to join.")
        first = len(chunks[at])
        chunks[at:at + 2] = [chunks[at] + chunks[at + 1]]
        if per > 0 and len(chunks[at]) > per and first % per == 0:
            # the joined words would be cut back into the same slides, so nothing would change on screen
            raise PresenterError(f"Together they are {len(chunks[at])} lines, more than the {per} lines a slide this song shows. Set the song's lines per slide higher, or to as written.")
    _edit_slide(self, asked, change)


def do_song_delete(self, asked, cues):
    song_id = _need_id(asked)
    if any(i["type"] == "song" and i["songId"] == song_id for i in self.service["items"]):
        raise PresenterError("That song is in the service. Remove it from the service first.")
    if self.songs.pop(song_id, None) is None:
        raise PresenterError("That song is no longer in the library.")
    self._save_songs()


def do_heard_dismiss(self, asked, cues):
    self.heard = [h for h in self.heard if h["ref"] != asked.get("ref")]


def do_bible_remove(self, asked, cues):
    bible_id = _need_id(asked)
    if any(i["type"] == "bible" and bible_id in i["bibles"] for i in self.service["items"]):
        raise PresenterError("That Bible is in the service. Remove its passages from the service first.")
    if not any(b["id"] == bible_id for b in self.bibles):
        raise PresenterError("That Bible is no longer on this computer.")
    self.bibles = [b for b in self.bibles if b["id"] != bible_id]
    write_json(self.folder / "bibles.json", {"bibles": self.bibles})
    self._bible_text.pop(bible_id, None)
    (self.folder / "bibles" / f"{bible_id}.json").unlink(missing_ok=True)


def do_service_add(self, asked, cues):
    kind = asked.get("type")
    place = asked.get("at")
    if place is not None and type(place) is not int:
        raise PresenterError("Choose where the item goes.")
    if len(self.service["items"]) >= SERVICE_MOST:
        raise PresenterError(f"A service holds up to {SERVICE_MOST} items.")
    if kind == "song":
        song_id = _need_id(asked, "songId")
        if song_id not in self.songs:
            raise PresenterError("That song is not in the library.")
        item = {"type": "song", "songId": song_id, "order": ""}
        if asked.get("arrangement"):
            name = check_arrangement_name(asked["arrangement"])
            order = (self.songs[song_id].get("arrangements") or {}).get(name)
            if order is None:
                raise PresenterError(f'The song has no arrangement called "{name}".')
            item.update(order=order, arrangement=name)
    elif kind == "text":
        title = asked.get("title", "")
        if not isinstance(title, str) or len(title) > 120:
            raise PresenterError("The title is too long.")
        item = {"type": "text", "title": title.strip() or "Text", "slides": text_slides(asked.get("text", "")), "cues": {},
                "look": self._check_text_look(asked.get("look", "")), "style": check_style(asked.get("style", "full"))}
    elif kind in ("picture", "video"):
        name = asked.get("file")
        if self.media_file(name) is None:
            raise PresenterError("That picture or video is not on this computer.")
        title = str(asked.get("title") or "")[:120]
        if kind == "picture":
            item = {"type": "pictures", "title": title or "Picture", "pictures": [{"file": name, "title": title}], "cues": {}}
        else:
            if Path(name).suffix not in VIDEOS:
                raise PresenterError("That file is not a video.")
            item = {"type": "video", "title": title or "Video", "file": name, "loop": bool(asked.get("loop")), "cues": {}}
    elif kind == "countdown":
        title = str(asked.get("title") or "")[:120].strip()
        item = {"type": "countdown", "title": title or "Countdown", "to": check_clock(asked.get("to")),
                "text": check_words(asked.get("text", "")), "then": check_then(asked.get("then", "stay")), "cues": {}}
    elif kind == "bible":
        import bible
        try:
            ref = bible.parse_reference(asked.get("ref"))
        except bible.BibleError as error:
            raise PresenterError(str(error)) from None
        chosen = asked.get("bibles")
        known = {b["id"] for b in self.bibles}
        if not isinstance(chosen, list) or not 1 <= len(chosen) <= 2 or \
                not all(isinstance(c, str) and c in known for c in chosen) or len(set(chosen)) != len(chosen):
            raise PresenterError("Choose one Bible, or two to show side by side.")
        editions = []
        for bible_id in chosen:
            name, text = next(b["name"] for b in self.bibles if b["id"] == bible_id), self._bible(bible_id)
            if not text:
                raise PresenterError(f"{name} could not be read. Import it again.")
            editions.append((name, text))
        expanded = bible.expand_joined((text for _, text in editions), ref)
        lasts = []
        for name, text in editions:
            if not bible.passage(text, expanded):
                raise PresenterError(f"{bible.reference_text(expanded)} is not in {name}.")
            lasts.append((bible.passage(text, dict(ref, verse=0))[-1][1], name))
        if ref["to"] > max(lasts)[0]:
            raise PresenterError(f"{bible.reference_text(dict(ref, verse=0))} ends at verse {max(lasts)[0]} in {max(lasts)[1]}.")
        per = asked.get("perSlide", 0)
        if type(per) is not int or not 0 <= per <= 6:
            raise PresenterError("Show 1 to 6 verses on a slide.")
        item = {"type": "bible", "title": bible.reference_text(ref), "ref": bible.reference_text(ref), "bibles": chosen, "cues": {}}
        self.heard = [h for h in self.heard if h["ref"] != item["ref"]]
        if per:
            item["perSlide"] = per
    else:
        raise PresenterError("Add a song, text, a picture, a video, a countdown or a Bible passage.")
    items = self.service["items"]
    item["id"] = new_id()
    items.insert(len(items) if place is None else max(0, min(place, len(items))), item)
    self._save_service()
    asked["_id"] = item["id"]


def _check_text_version(item, asked):
    if item["type"] == "text" and asked.get("textVersion", "legacy") != item.get("textVersion", "legacy"):
        raise PresenterError("The text changed. Reopen the item and try again.")


def _typed_repeats(item, song, text):
    """Match the unchanged ends first, then moved sections in recording order."""
    before = resolve_order(dict(song, order=item.get("order") or song.get("order", "")))
    after = resolve_order(dict(song, order=text))
    previous = item.get("recordingRepeats") or [before[:i].count(n) for i, n in enumerate(before)]
    places = [None] * len(after)
    start = 0
    while start < min(len(before), len(after)) and before[start] == after[start]:
        places[start] = start
        start += 1
    i, j = len(before) - 1, len(after) - 1
    while min(i, j) >= start and before[i] == after[j]:
        places[j] = i
        i, j = i - 1, j - 1
    remaining = list(range(start, i + 1))
    for k in range(start, j + 1):
        for place in remaining:
            if before[place] == after[k]:
                remaining.remove(place)
                places[k] = place
                break
    return _recording_repeats(after, places, previous)


def _recording_repeats(indexes, places, previous):
    repeats = [previous[pos] if pos is not None else None for pos in places]
    for i, section in enumerate(indexes):
        if repeats[i] is None:
            used = {n for n, index in zip(repeats, indexes) if index == section}
            repeats[i] = next(n for n in range(len(used) + 1) if n not in used)
    return repeats


def do_service_update(self, asked, cues):
    item = self._item(_need_id(asked))
    if item is None:
        raise PresenterError("That item is no longer in the service.")
    arranging = item["type"] == "song" and ("order" in asked or "arrangement" in asked)
    if arranging:
        if self.live["itemId"] == item["id"] and self.live.get("tracks") and self.live["showing"]:
            raise PresenterError("Clear the song before changing its order.")
        original, item = item, dict(item)
    editing = item["type"] == "text" and any(k in asked for k in ("title", "text", "style", "look"))
    if editing:
        _check_text_version(item, asked)
        if self.live["itemId"] == item["id"] and self.live["showing"]:
            raise PresenterError("Clear the slides before changing this item.")
        # Stage the entire edit before replacing anything, even if a later field fails validation.
        original = item
        item = dict(item, textVersion=new_id())
        if "look" in asked:
            item["look"] = self._check_text_look(asked["look"])
    if "title" in asked and item["type"] != "song":
        if not isinstance(asked["title"], str) or len(asked["title"]) > 120:
            raise PresenterError("The title is too long.")
        item["title"] = asked["title"].strip() or item.get("title", "")
    if "text" in asked and item["type"] != "countdown":
        if item["type"] != "text":
            raise PresenterError("Only a text item has text.")
        slides = text_slides(asked["text"])
        before = item.get("slides", [])
        if item.get("cues") and slides != before:
            for key in item["cues"]:
                words = before[int(key)]
                if before.count(words) != 1 or slides.count(words) != 1:
                    raise PresenterError("Remove the affected slide cue before changing or duplicating its words.")
            item["cues"] = move_cues(item["cues"], before, slides)
        item["slides"] = slides
    if "key" in asked:
        key = asked["key"]
        if item["type"] != "song" or not isinstance(key, str) or (key and not MUSIC_KEY.fullmatch(key)):
            raise PresenterError("Choose a song key like G, Bb or F#m.")
        item["key"] = key
    if "order" in asked:
        if item["type"] != "song" or not isinstance(asked["order"], str) or len(asked["order"]) > 400:
            raise PresenterError("Only a song has an order.")
        song = self.songs.get(item["songId"])
        if song and asked["order"].strip():
            song_slides(dict(song, order=asked["order"]), self.settings["linesPerSlide"])   # a missing section or too many slides is refused
            try:
                repeats = _typed_repeats(item, song, asked["order"].strip())
            except PresenterError:  # repairing a stale order
                item.pop("recordingRepeats", None)
            else:
                item["recordingRepeats"] = repeats
        else:
            item.pop("recordingRepeats", None)
        item["order"] = asked["order"].strip()
        item.pop("arrangement", None)
    if "arrangement" in asked:
        if item["type"] != "song":
            raise PresenterError("Only a song has arrangements.")
        song = self.songs.get(item["songId"])
        if not asked["arrangement"]:
            item.pop("recordingRepeats", None)
            item.update(order="")   # the song's own order
            item.pop("arrangement", None)
        else:
            name = check_arrangement_name(asked["arrangement"])
            order = (song.get("arrangements") or {}).get(name) if song else None
            if order is None:
                raise PresenterError(f'The song has no arrangement called "{name}".')
            item.pop("recordingRepeats", None)
            item.update(order=order, arrangement=name)
    if "loop" in asked:
        if item["type"] not in ("video", "text", "pictures"):
            raise PresenterError("Only a video or a set of slides loops.")
        item["loop"] = bool(asked["loop"])
    if "advance" in asked:
        if item["type"] not in ("text", "pictures"):
            raise PresenterError("Only text and picture slides move on by themselves.")
        item["advance"] = check_advance(asked["advance"])
    if "style" in asked:
        if item["type"] != "text":
            raise PresenterError("Only text can be a lower third.")
        item["style"] = check_style(asked["style"])
    if item["type"] == "countdown":
        if "to" in asked:
            item["to"] = check_clock(asked["to"])
        if "text" in asked:
            item["text"] = check_words(asked["text"])
        if "then" in asked:
            item["then"] = check_then(asked["then"])
        if self.live["itemId"] == item["id"] and self.live["slide"] == 0:
            self.live["until"] = countdown_end(item["to"], self.clock())
    if "cue" in asked:
        item["cue"] = check_cue(asked["cue"])
    live = self.live
    if editing or arranging:
        self._replace_revision(original, item)
        if arranging and live["itemId"] == item["id"]:
            live["showing"] = False
        return
    if live["itemId"] == item["id"] and live["slide"] is not None and live["slide"] >= len(self._slides(item)):
        live.update(slide=None, showing=False)
    self._save_service()


def do_service_move(self, asked, cues):
    items = self.service["items"]
    item = self._item(_need_id(asked))
    to = asked.get("to")
    if item is None or type(to) is not int:
        raise PresenterError("Choose an item and where it goes.")
    items.remove(item)
    items.insert(max(0, min(to, len(items))), item)
    self._save_service()


def do_service_remove(self, asked, cues):
    item = _slide_target(self, asked, "id")
    if self.live["itemId"] == item["id"] and self.live["showing"]:
        raise PresenterError("Clear the slide before removing the item that is live.")
    self.service["items"].remove(item)
    if self.live["itemId"] == item["id"]:
        self.live.update(itemId=None, slide=None, since=None)
    self._save_service()


def do_service_new(self, asked, cues):
    if self.live["showing"] or self.live["media"]:
        raise PresenterError("Clear the screens before starting a new service.")
    title = asked.get("title", "")
    if not isinstance(title, str) or len(title) > 120:
        raise PresenterError("The title is too long.")
    self.service = {"title": title.strip(), "items": []}
    self.heard = []
    self.live.update(itemId=None, slide=None, since=None)
    self._save_service()


def _slide_target(self, asked, key="itemId"):
    """Check the rendered revision under the change lock before a destructive or live action."""
    item = self._item(_need_id(asked, key))
    if item is None:
        raise PresenterError("That item is no longer in the service.")
    _check_text_version(item, asked)
    version = self._deck_version(item)
    if version is not None and asked.get("deckVersion", "legacy") != version:
        raise PresenterError("The PowerPoint changed. Reopen it and choose the slide again.")
    return item


def _linked_song(self, asked):
    """Use the exact service item and source song, never a matching title."""
    item = _slide_target(self, asked)
    song = _song_for(self, asked)
    if item["type"] != "song" or item["songId"] != song["id"]:
        raise PresenterError("The Presenter song changed. Choose it again.")
    order = resolve_order(dict(song, order=item.get("order") or song.get("order", "")))
    return item, song, order


def do_tracks_take(self, asked, cues):
    """Take the first slide of a specific occurrence, without triggering MIDI."""
    item, song, order = _linked_song(self, asked)
    part = asked.get("part")
    key = item.get("key") or song.get("key") or (item.get("music") or {}).get("sourceKey", "")
    slides = self._slides(item)
    live = self.live
    rev, take = asked.get("rev"), asked.get("take")
    if type(rev) is not int or type(take) is not int:
        raise PresenterError("Refresh Presenter before playing.")
    # A volunteer can advance within the outgoing section between poll and take.
    # Accept exactly one intervening manual take, never a clear, black or new song.
    manual = (rev == getattr(self, "_manual_from", None) and take + 1 == live["take"] and not live.get("tracks")
              and live["showing"] and live["itemId"] == item["id"]
              and type(asked.get("outgoing")) is int and live["slide"] is not None
              and live["slide"] < len(slides) and slides[live["slide"]]["part"] == asked["outgoing"])
    if ((live["black"] and asked.get("start") is not True) or (not manual and (rev != self.rev or take != live["take"]))
            or asked.get("key") != key or type(part) is not int or not 0 <= part < len(order)
            or asked.get("parts") != [song["sections"][i]["label"] for i in order]):
        raise PresenterError("Presenter changed or the sections no longer match. Check the song before linking again.")
    starts = [(i, slide) for i, slide in enumerate(slides) if slide["piece"] == 0]
    if [slide["section"] for _, slide in starts] != order:
        raise PresenterError("Presenter cannot display the full arrangement. Check its slides.")
    self._go(item["id"], starts[part][0], [])
    self.live["tracks"] = True


def _renamed_order(old, new, order):
    """Resolve first. Changing a label can also change what a short name means."""
    if not order:
        return order
    indexes = resolve_order(dict(old, order=order))
    return _stored_order(new, indexes, order)


def _stored_order(new, indexes, original=None):
    labels = [new["sections"][i]["label"] for i in indexes]
    for value in (original, ", ".join(labels), " ".join(short_of(label) for label in labels)):
        if value is None:
            continue
        if len(value) <= 400:
            try:
                if resolve_order(dict(new, order=value)) == indexes:
                    return value
            except PresenterError:
                pass
    raise PresenterError("That name cannot preserve a saved order. Try a shorter or more distinct name.")


def do_tracks_order(self, asked, cues):
    """Update just the linked service item, never the library arrangement."""
    item, song, order = _linked_song(self, asked)
    expected, indexes = asked.get("order"), asked.get("next")
    if (not isinstance(expected, list) or expected != order or not all(type(i) is int for i in expected)
            or asked.get("was") != [song["sections"][i]["label"] for i in order]):
        raise PresenterError("The Presenter arrangement changed. Reopen the song and try again.")
    if (not isinstance(indexes, list) or not 1 <= len(indexes) <= SLIDES_MOST
            or not all(type(i) is int and 0 <= i < len(song["sections"]) for i in indexes)):
        raise PresenterError("Choose a valid order of existing song sections.")
    if self.live["itemId"] == item["id"] and self.live["showing"]:
        raise PresenterError("Clear the song before changing its order.")
    revision = dict(item, order=_stored_order(song, indexes))
    revision.pop("arrangement", None)
    revision.pop("recordingRepeats", None)
    # Positions distinguish two adjacent choruses even when their labels are identical.
    # Persist the zero-based recording occurrence, independent of slide boundaries.
    if "places" in asked:
        places = asked["places"]
        saved = item.get("recordingRepeats", [])
        if (not isinstance(places, list) or len(places) != len(indexes)
                or asked.get("recordingRepeats") != saved
                or any(pos is not None and (type(pos) is not int or not 0 <= pos < len(order)
                                            or order[pos] != index)
                       for pos, index in zip(places, indexes))):
            raise PresenterError("The section positions changed. Refresh the song and try again.")
        previous = saved or [order[:i].count(section) for i, section in enumerate(order)]
        if len(previous) != len(order):
            raise PresenterError("Reset the arrangement before changing the section positions.")
        revision["recordingRepeats"] = _recording_repeats(indexes, places, previous)
    song_slides(dict(song, order=revision["order"]), self.settings["linesPerSlide"])
    self._replace_revision(item, revision)


def do_section_rename(self, asked, cues):
    _, song, order = _linked_song(self, asked)
    index, expected, label = asked.get("section"), asked.get("order"), asked.get("label")
    if (type(index) is not int or index not in order or not isinstance(expected, list)
            or not all(type(i) is int for i in expected) or expected != order
            or song["sections"][index]["label"] != asked.get("was")):
        raise PresenterError("The section order or name changed. Reopen the song and try again.")
    if (not isinstance(label, str) or not 1 <= len(label.strip()) <= 40
            or any(c in label for c in ",[]") or not label.isprintable() or not tidy_label(label)):
        raise PresenterError("Use a section name of 1 to 40 characters without brackets or commas.")
    label = tidy_label(label)
    live = self._item(self.live["itemId"])
    if self.live["showing"] and live and live.get("songId") == song["id"]:
        raise PresenterError("Clear the song before renaming a section.")
    old_label = song["sections"][index]["label"]
    sections = list(song["sections"])
    sections[index] = dict(sections[index], label=label)
    made = dict(song, sections=sections)
    made["order"] = _renamed_order(song, made, song.get("order", ""))
    made["arrangements"] = {name: _renamed_order(song, made, value)
                            for name, value in (song.get("arrangements") or {}).items()}
    check_song(made)
    items = []
    for item in self.service["items"]:
        if item.get("songId") == song["id"]:
            item = dict(item, order=_renamed_order(song, made, item.get("order", "")))
            music = item.get("music")
            if music and label != old_label:
                charts = dict(music["sections"])
                if label in charts:
                    raise PresenterError("Another chart already uses that section name.")
                if old_label in charts:
                    charts[label] = charts.pop(old_label)
                    item["music"] = dict(music, sections=charts)
        items.append(item)
    # Validate every reference before writing. Restore the original library if
    # the service cannot be written, and publish only after both writes succeed.
    songs = dict(self.songs)
    songs[song["id"]] = made
    service = dict(self.service, items=items)
    write_json(self.folder / "songs.json", {"songs": sorted(songs.values(), key=lambda s: s["title"].lower())})
    if service != self.service:
        try:
            write_json(self.folder / "service.json", service)
        except OSError:
            self._save_songs()
            raise
    self.songs, self.service = songs, service


def do_take(self, asked, cues):
    self._go(_slide_target(self, asked)["id"], asked.get("slide"), cues)


def do_step(self, asked, cues):
    by = 1 if asked["command"] == "next" else -1
    believed = asked.get("from")
    if isinstance(believed, dict) and (believed.get("itemId"), believed.get("slide")) != (self.live["itemId"], self.live["slide"]):
        raise PresenterError("The screens moved on before this press arrived; nothing was changed.")
    step = self._step(by)
    if step is None:
        raise PresenterError("That is the end of the service." if by > 0 else "That is the start of the service.")
    self._go(*step, cues)


def do_clear(self, asked, cues):
    self._clear(asked.get("layer", "all"))


def do_media(self, asked, cues):
    """Put a picture or video behind the words (a worship loop), or take it away with null."""
    name = asked.get("file")
    if name is None:
        self.live["media"] = None
        return
    if self.media_file(name) is None:
        raise PresenterError("That picture or video is not on this computer.")
    self.live.update(media={"file": name, "video": Path(name).suffix in VIDEOS}, black=False)


def do_message(self, asked, cues):
    text = asked.get("text", "")
    if not isinstance(text, str) or len(text) > MESSAGE_MOST:
        raise PresenterError("The stage message is too long.")
    self.live["message"] = text.strip()


def do_cue_set(self, asked, cues):
    """Set or clear the MIDI cue on one slide. On a song the cue belongs to that slide of its section,
    so it goes out each time the song reaches it, in this service and the next."""
    item = _slide_target(self, asked)
    slide = asked.get("slide")
    slides = self._slides(item)
    if type(slide) is not int or not 0 <= slide < len(slides):
        raise PresenterError("That slide is no longer in the item.")
    cue = check_cue(asked.get("cue"))
    if item["type"] == "song":
        song = self.songs[item["songId"]]
        section, piece = song["sections"][slides[slide]["section"]], slides[slide].get("piece", 0)
        if piece == 0:
            section["cue"] = cue
        elif cue:
            section.setdefault("cues", {})[str(piece)] = cue
        else:
            section.get("cues", {}).pop(str(piece), None)
        self._save_songs()
    else:
        item.setdefault("cues", {})
        if cue:
            item["cues"][str(slide)] = cue
        else:
            item["cues"].pop(str(slide), None)
        self._save_service()


def do_cue_test(self, asked, cues):
    cues.append(check_cue(asked.get("cue")))


def check_looks(looks):
    """Named looks for the audience screen. A song can wear one: its font, size, colour, where the
    words sit, capitals and shadow are laid over the theme while it is on screen."""
    if not isinstance(looks, list) or len(looks) > LOOKS_MOST:
        raise PresenterError(f"Keep up to {LOOKS_MOST} looks.")
    kept, names = [], set()
    for look in looks:
        if not isinstance(look, dict):
            raise PresenterError("Each look has a name and how the words look.")
        name = look.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > LOOK_NAME_MOST:
            raise PresenterError(f"Give each look a name of up to {LOOK_NAME_MOST} characters.")
        name = name.strip()
        if name.lower() in names:
            raise PresenterError(f'Two looks are called "{name}".')
        names.add(name.lower())
        made = {"name": name}
        for key in ("font", "color", "background"):
            value = look.get(key, "")
            if not isinstance(value, str) or len(value) > 80 or re.search(r"[;{}<>\\]", value):
                raise PresenterError("A colour or font name is too long or has characters a style cannot hold.")
            if value:
                made[key] = value
        if look.get("size") not in (None, ""):
            if not isinstance(look["size"], (int, float)) or isinstance(look["size"], bool) or not 1 <= look["size"] <= 30:
                raise PresenterError("Choose a text size that fits the screen.")
            made["size"] = float(look["size"])
        if look.get("position") not in (None, ""):
            if look["position"] not in ("center", "top", "bottom"):
                raise PresenterError("Choose where the words sit.")
            made["position"] = look["position"]
        for key in ("uppercase", "shadow"):
            if look.get(key) is not None:
                made[key] = bool(look[key])
        kept.append(made)
    return kept


def do_settings(self, asked, cues):
    given = asked.get("settings")
    if not isinstance(given, dict):
        raise PresenterError("Send the settings.")
    settings = merge(self.settings, {k: v for k, v in given.items() if k != "outputKey"})
    theme, lyrics, midi = settings["theme"], settings["lyrics"], settings["midi"]
    if not (type(settings["linesPerSlide"]) is int and 0 <= settings["linesPerSlide"] <= 12):
        raise PresenterError("Lines per slide is 0 (as written) to 12.")
    if not re.fullmatch(r"\d{0,12}", str(settings["ccliLicense"])):
        raise PresenterError("A CCLI licence number is digits only.")
    for box, most in ((theme, 30.0), (lyrics, 20.0)):
        if not (isinstance(box["size"], (int, float)) and 1 <= box["size"] <= most):
            raise PresenterError("Choose a text size that fits the screen.")
    for value in (theme["font"], theme["color"], theme["background"], lyrics["color"], lyrics["band"]):
        if not isinstance(value, str) or len(value) > 80 or re.search(r"[;{}<>\\]", value):
            raise PresenterError("A colour or font name is too long or has characters a style cannot hold.")
    if theme["position"] not in ("center", "top", "bottom") or lyrics["position"] not in ("bottom", "top"):
        raise PresenterError("Choose where the words sit.")
    if theme["backgroundMedia"] and self.media_file(theme["backgroundMedia"]) is None:
        raise PresenterError("That background is not on this computer.")
    if not isinstance(midi["output"], str) or not isinstance(midi["input"], str) or len(midi["output"]) > 120 or len(midi["input"]) > 120:
        raise PresenterError("Choose a MIDI port by its name.")
    if midi["inputMode"] not in ("off", "index") or midi["slideFrom"] not in ("note", "velocity"):
        raise PresenterError("Choose how MIDI in picks a slide.")
    if type(midi["inputChannel"]) is not int or not 0 <= midi["inputChannel"] <= 16 or type(midi["base"]) is not int or midi["base"] not in (0, 1):
        raise PresenterError("The MIDI in channel is 0 (any) to 16, and slides count from 0 or 1.")
    settings["looks"] = check_looks(settings["looks"])
    mapped = []
    if not isinstance(midi["map"], list) or len(midi["map"]) > 32:
        raise PresenterError("Up to 32 MIDI notes can be given actions.")
    for entry in midi["map"]:
        try:
            channel, note, command = int(entry["channel"]), int(entry["note"]), entry["command"]
        except (KeyError, TypeError, ValueError):
            raise PresenterError("A MIDI action has a channel, a note and what it does.") from None
        if not (0 <= channel <= 16 and 0 <= note <= 127) or command not in INPUT_COMMANDS:
            raise PresenterError("A MIDI action has a channel (0 for any), a note and one of: " + ", ".join(INPUT_COMMANDS) + ".")
        mapped.append({"channel": channel, "note": note, "command": command})
    midi["map"] = mapped
    if settings["linesPerSlide"] != self.settings["linesPerSlide"]:
        # songs that use the service's lines per slide are cut anew; their cues stay with their lines
        recut = False
        for song in self.songs.values():
            old_per, new_per = lines_per(song, self.settings["linesPerSlide"]), lines_per(song, settings["linesPerSlide"])
            if old_per != new_per and any(x.get("cues") for x in song["sections"]):
                for section in song["sections"]:
                    recut_cues(section, old_per, new_per)
                recut = True
        if recut:
            self._save_songs()
    self.settings = settings
    write_json(self.folder / "settings.json", self.settings)
    if self.midi is not None:
        try:
            self.midi.choose_input(midi["input"])
        except Exception:
            pass


COMMANDS = {
    "song.save": do_song_save, "song.delete": do_song_delete, "song.set": do_song_set,
    "arrangement.save": do_arrangement_save, "arrangement.delete": do_arrangement_delete,
    "slide.edit": do_slide_edit, "slide.split": do_slide_split, "slide.merge": do_slide_merge,
    "bible.remove": do_bible_remove, "heard.dismiss": do_heard_dismiss,
    "service.add": do_service_add, "service.update": do_service_update, "service.move": do_service_move,
    "service.remove": do_service_remove, "service.new": do_service_new,
    "tracks.take": do_tracks_take, "tracks.order": do_tracks_order, "section.rename": do_section_rename,
    "take": do_take, "next": do_step, "back": do_step, "clear": do_clear, "media": do_media, "message": do_message,
    "cue.set": do_cue_set, "cue.test": do_cue_test, "settings.save": do_settings,
}
