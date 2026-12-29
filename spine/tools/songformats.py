"""Read songs written in OpenLyrics (XML) or SongPro (text) for the song library.

Both readers return the song as presenter.check_song takes it, with chords inline in [brackets].
They do not go through presenter.parse_song: it finds headings, credits and chord lines by how a
line looks, and these files say what each part is.

OpenLyrics: https://docs.openlyrics.org (0.8 and 0.9; chords, comments and formatting tags are
read or dropped, a verse's translations are left out, and repeated lines are written out).
SongPro: https://songpro.org (@attributes, # sections, [chords] in the words; comments, measures
and tablature are left out because they are not sung)."""
import re
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

from presenter import INLINE, SECTIONS_MOST, TEXT_MOST, sung_line, tidy_label

OPENLYRICS_NS = "http://openlyrics.info/namespace/2009/song"
# OpenLyrics verse names: a letter for the kind, then an optional number and part letter ("v1", "c", "v2a").
OPENLYRICS_KINDS = {"v": "Verse", "c": "Chorus", "p": "Pre-Chorus", "b": "Bridge", "e": "Ending", "i": "Intro",
                    "o": "Other", "t": "Tag", "r": "Refrain", "in": "Interlude", "inst": "Instrumental"}
# Chord structures OpenLyrics 0.9 names, as a chord chart writes them. Others are left off the root.
STRUCTURES = {"": "", "maj": "", "min": "m", "m": "m", "dom7": "7", "maj7": "maj7", "min7": "m7", "m7": "m7",
              "sus2": "sus2", "sus4": "sus4", "dim": "dim", "aug": "aug", "add9": "add9", "6": "6", "min6": "m6",
              "9": "9", "dom9": "9", "maj9": "maj9", "min9": "m9", "7sus4": "7sus4", "dim7": "dim7", "power": "5",
              "halfdim7": "m7b5", "halfdim9": "m9b5", "minmaj7": "mmaj7", "minmaj9": "mmaj9", "aug7": "aug7", "aug9": "aug9",
              "augmaj7": "maj7#5", "maj6": "6", "dom9b": "7b9"}
MINOR = re.compile(r"min|halfdim|m3")   # one of these that is not in STRUCTURES is still minor
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
BREAK, EDGE = "\0", "\1"   # stand for <br/> and the ends of a <line> while the words are read; XML text can never hold them
DEEPEST = 50        # elements inside one another
VERSES_MOST = 5000  # verses in a file, counting every language
ORDER_MOST = 400
REPEAT_MOST = 20   # times one group of lines may say it is sung
TABLATURE = re.compile(r"\s*[A-Za-z]?[#b]?\s*:?\|[-0-9xXhpbrstv/\\~|.()* ]*")   # and at least one "-"
SONGPRO_ATTRIBUTE = re.compile(r"^\s*[@!]\s*([A-Za-z_][\w-]*)\s*=(.*)$")


class SongFormatError(ValueError):
    pass


def looks_like_openlyrics(text):
    head = text.lstrip("\ufeff \t\r\n")[:2000]
    return head.startswith("<") and OPENLYRICS_NS in head


def looks_like_songpro(text):
    """SongPro has @title= style attributes or "# Verse 1" headings. A SongBeamer file (also .sng)
    has "#Title=" lines with no space, which this does not read."""
    if re.search(r"^#[A-Za-z]+=", text, re.M) or re.search(r"^[ \t]*\{[ \t]*[a-z_]+[ \t]*[:}]", text, re.M | re.I):
        return False   # SongBeamer, or ChordPro (whose "#" lines are comments)
    return bool(re.search(r"^@(title|artist|key|capo|tempo)\s*=", text, re.M | re.I)
                or re.search(r"^#\s+\S", text, re.M) and re.search(r"\[[A-G][^\]\n]{0,10}\]", text))


def looks_like_songbeamer(text):
    return bool(re.search(r"^#(Title|LangCount|Editor|Version)=", text, re.M))


def _line(value, most):
    """A title, name or notice on one line, however the file wraps it."""
    return re.sub(r"\s+", " ", value or "").strip()[:most].strip()


def _anchor_chords(lines, chords):
    """Chords on a line of their own go to the start of the next line of words in the same group, or
    the end of the last one. On a line alone, "[D]" would read as a section named D. Other brackets
    are words or marks: see sung_line."""
    out, waiting = [], ""
    for line in lines:
        line = sung_line(line, chords)
        if line is None:
            continue
        words = INLINE.sub("", line).strip()
        if line.strip() and not words:
            waiting += "".join(m[0] for m in INLINE.finditer(line))
            continue
        if waiting and words:
            line, waiting = waiting + line.lstrip(), ""
        elif waiting and out and out[-1]:
            out[-1], waiting = out[-1] + waiting, ""
        out.append(line)
    if waiting and out and out[-1]:
        out[-1] += waiting
    return "\n".join(out).strip("\n")


def _label(text):
    """A label that check_song, which tidies it again, will not change: the order names it."""
    label = re.sub(r"[\[\],\s]+", " ", text)
    while label != tidy_label(label):
        label = tidy_label(label)
    return label or "Verse"


def _song(name, title, author, ccli, copyright_, key, parts, order=(), chords=False):
    """A song as presenter.check_song takes it. parts is [(name in the file, label, lines)] and order
    the names in the order they are sung. Parts with no words (an intro's chords) are left out."""
    sections, labels = [], {}
    for part, label, lines in parts:
        text = _anchor_chords(lines, chords)
        if not INLINE.sub("", text).strip():
            continue
        if len(sections) == SECTIONS_MOST:
            raise SongFormatError(f"A song can have up to {SECTIONS_MOST} sections.")
        label = _label(label)
        used, number, base = {s["label"].lower() for s in sections}, 2, _label(label[:36])
        while label.lower() in used:
            label, number = f"{base} {number}", number + 1
        labels.setdefault(part, label)
        sections.append({"label": label, "text": text})
    if not sections:
        raise SongFormatError("No words were found in that song.")
    sung = ""
    for part in order:
        if part in labels:
            longer = (sung + ", " if sung else "") + labels[part]
            if len(longer) > ORDER_MOST:
                raise SongFormatError("That song's verse order is too long.")
            sung = longer
    song = {"title": _line(title, 120) or _line(re.sub(r"\.(xml|sng|songpro|txt)$", "", Path(name or "").name, flags=re.I), 120) or "Untitled song",
            "author": _line(author, 200), "ccli": re.sub(r"\D", "", ccli or "")[:12], "copyright": _line(copyright_, 300),
            "order": sung, "lines": 0, "sections": sections}
    if _key(key):
        song["key"] = _key(key)
    return song


def _key(value):
    value = (value or "").strip()
    return value if re.fullmatch(r"[A-G][b#]?m?", value) else ""


# ---- OpenLyrics ----
def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _chord_name(element):
    name = element.get("name")
    if name:
        return name.strip()
    root = (element.get("root") or "").strip()
    if not root:
        return ""
    structure = (element.get("structure") or "").strip()
    chord = root + STRUCTURES.get(structure, "m" if MINOR.match(structure) else "")
    bass = (element.get("bass") or "").strip()
    return chord + ("/" + bass if bass else "")


def _lines_text(element):
    """The words of a <lines> element, with <br/> as new lines and chords inline as [G]."""
    out = [element.text or ""]

    def walk(node, depth):
        if depth > DEEPEST:
            raise SongFormatError("That OpenLyrics file nests its elements too deeply.")
        for child in node:
            tag = _local(child.tag)
            if tag == "br":
                out.append(BREAK)
            elif tag != "comment":   # a comment is a note for the singers, not sung
                if tag == "chord":
                    name = _chord_name(child)
                    if name:   # "[|]" stands for one SHOWTIME can't read: sung_line takes it out
                        out.append(f"[{name}]" if INLINE.fullmatch(f"[{name}]") else "[|]")
                edge = EDGE if tag == "line" else ""   # 0.7 wrote each line in an element of its own
                out.append(edge + (child.text or ""))
                walk(child, depth + 1)   # 0.9 chords can wrap the words they sit on, and <tag> formats them
                out.append(edge)
            out.append(child.tail or "")
    walk(element, 0)
    # Whitespace in the XML (indents, wrapped lines) is a space; only <br/> or a <line> starts a new line.
    # However many come together, they make one new line or one blank line.
    text = re.sub(r"[\0\1][\0\1 \t\r\n]*", lambda run: BREAK * min(2, run[0].count(BREAK) or 1), "".join(out))
    lines = [re.sub(r"[ \t\r\n]+", " ", line).strip() for line in text.split(BREAK)]
    sung = [at for at, line in enumerate(lines) if line]
    return lines[sung[0]:sung[-1] + 1] if sung else []


def _repeats(lines):
    """How many times a <lines> is sung."""
    times = (lines.get("repeat") or "").strip()
    if not re.fullmatch(r"[0-9]+", times):
        return 1
    if len(times) > 4 or int(times) > REPEAT_MOST:
        raise SongFormatError(f"Lines in that song say to repeat more than {REPEAT_MOST} times.")
    return max(1, int(times))


def _verse_lines(verse):
    """The lines of a <verse>, with a blank line between its groups and a repeated group written out."""
    body, size = [], 0

    def add(lines, times=1):
        nonlocal size
        words = sum(len(line) for line in lines)
        if not words:
            return
        size += words * times
        if size > TEXT_MOST:
            raise SongFormatError("A verse in that song is too long.")
        for _ in range(times):
            body.extend([""] if body else [])
            body.extend(lines)
    if not any(_local(child.tag) == "lines" for child in verse):
        add(_lines_text(verse))
        return body
    add([" ".join((verse.text or "").split())])
    for child in verse:
        if _local(child.tag) != "comment":
            add(_lines_text(child), _repeats(child))
        add([" ".join((child.tail or "").split())])   # words a file left outside <lines>
    return body


def _verse_label(name):
    match = re.fullmatch(r"([a-z]+)(\d{0,4})([a-z]?)", (name or "").strip().lower())
    if not match or match.group(1) not in OPENLYRICS_KINDS:
        return (name or "Verse").strip()[:40] or "Verse"
    kind, number, part = OPENLYRICS_KINDS[match.group(1)], match.group(2), match.group(3)
    label = kind + (" " + str(int(number)) if number else "")
    return label + (" " + part.upper() if part else "")


def _language(element):
    return (element.get(XML_LANG) or element.get("lang") or "").strip().lower()


def _name(verse):
    return (verse.get("name") or "").strip().lower()


def _split_name(name):
    """"v1a" as ("v", "1", "a"). "in" is an interlude, not part n of an intro. None for a name of the file's own."""
    if name in OPENLYRICS_KINDS:
        return name, "", ""
    match = re.fullmatch(r"([a-z]+?)(\d{0,4})([a-z]?)", name)
    return match.groups() if match and match[1] in OPENLYRICS_KINDS else None


def _whole(name):
    """The verse a name belongs to: "v1" for "v1a", and "c1" for "c"."""
    split = _split_name(name)
    return split[0] + (split[1] or "1") if split else name


def _ordered(entry, same):
    """The verses an entry of the order sings, from those of the same verse: the one it names, else its
    parts ("v1a", "v1b" for "v1"), else the only one of its kind ("c1" for "c")."""
    if entry in same:
        return [entry]
    split = _split_name(entry)
    if not split or split[2]:
        return []
    return [name for name in same if _split_name(name)[1] == split[1]] or same


def read_openlyrics(text, name=""):
    """A song from an OpenLyrics XML document."""
    if re.search(r"<!(DOCTYPE|ENTITY)", text, re.I):
        raise SongFormatError("That OpenLyrics file declares entities, which a song file never needs.")
    try:
        root = ET.fromstring(text.lstrip("\ufeff"))
    except ET.ParseError as error:
        raise SongFormatError(f"That OpenLyrics file is not well-formed XML ({error}).") from None
    if _local(root.tag) != "song":
        raise SongFormatError("That XML file is not an OpenLyrics song.")
    ns = {"o": OPENLYRICS_NS}
    props = root.find("o:properties", ns)

    def first(path):
        if props is None:
            return ""
        found = props.find(path, ns)
        return (found.text or "").strip() if found is not None else ""

    lyrics = root.find("o:lyrics", ns)
    if lyrics is None:
        raise SongFormatError("That OpenLyrics song has no lyrics.")
    verses = lyrics.findall("o:verse", ns)
    if len(verses) > VERSES_MOST:
        raise SongFormatError(f"A song can have up to {SECTIONS_MOST} sections.")
    # A song with translations repeats each verse once per language; keep the song's own language. When the
    # song does not say, it is that of the verses with none if one of them is also there in another language,
    # else English if a verse is, else the first verse's.
    own, marked = _language(root), [language for language in map(_language, verses) if language]
    if not own and marked:
        plain = {_whole(_name(verse)) for verse in verses if _name(verse) and not _language(verse)}
        if not any(_language(verse) and _whole(_name(verse)) in plain for verse in verses):
            english = next((language for language in marked if language.split("-")[0] == "en"), "")
            own = english if english and len(marked) < len(verses) else marked[0]

    def foreign(element):
        """The language an element names, or "" for the song's own ("en-US" is "en")."""
        named = _language(element)
        return "" if own and named.split("-")[0] == own.split("-")[0] else named
    languages = [foreign(verse) for verse in verses]
    keep = "" if "" in languages else next(iter(languages), "")
    named, taken, unnamed, size = {}, {_name(verse) for verse in verses}, 0, 0
    for verse, language in zip(verses, languages):
        part = _name(verse)
        if not part:
            if language != keep:
                continue
            unnamed += 1
            while f"v{unnamed}" in taken:
                unnamed += 1
            part = f"v{unnamed}"
        lines = _verse_lines(verse)
        size += sum(len(line) + 1 for line in lines)
        if size > 10 * TEXT_MOST:   # in all its languages
            raise SongFormatError("That song is too long.")
        if INLINE.sub("", _anchor_chords(lines, False)).strip():
            named.setdefault(part, []).append((language, _language(verse), bool(verse.get("translit")), lines))
    # A verse that is only in another language is sung in that one, unless it translates one that is kept,
    # which can be split differently ("v1" for "v1a" and "v1b").
    sung_in = {}
    for wanted in (True, False):
        for part, found in named.items():
            for language, *_ in found:
                if (language == keep) == wanted:
                    sung_in.setdefault(_whole(part), language)
    parts = []
    for part, found in named.items():
        found = [verse for verse in found if verse[0] == sung_in[_whole(part)]]
        found = [verse for verse in found if not verse[2]] or found   # words before a spelling-out
        # One of them: a verse with no language, else one with the song's, else the first ("en-US" beside "en-GB").
        said = {verse[1] for verse in found}
        said = "" if "" in said else own if own in said else found[0][1] if found else ""
        found = [verse for verse in found if verse[1] == said]
        body, had = [], set()
        for *_, lines in found:
            words = INLINE.sub("", " ".join(lines)).lower()
            words = "".join(c for c in words if unicodedata.category(c)[0] in "LMN") or words
            if words not in had:   # the same words twice are one verse
                had.add(words)
                body.extend([""] if body else [])
                body.extend(lines)
        if body:
            parts.append((part, _verse_label(part), body))
    titles = [] if props is None else [t for t in props.findall("o:titles/o:title", ns) if (t.text or "").strip()]
    # The title in the song's language, not one spelled out in other letters.
    titles.sort(key=lambda title: (bool(title.get("translit")), foreign(title) not in ("", keep)))
    authors = {}   # each once, without the translators of a language left out
    for author in [] if props is None else props.findall("o:authors/o:author", ns):
        if (author.text or "").strip() and not (author.get("type") == "translation"
                                                   and foreign(author) not in ("", keep, "" if own else "en")):
            authors.setdefault(author.text.strip())
    names = {}   # the verses with words, by the verse they belong to
    for part in sorted(part for part, _, _ in parts):
        names.setdefault(_whole(part), []).append(part)
    silent = {_name(played) for played in lyrics.findall("o:instrument", ns)} - {part for part, _, _ in parts}
    entries = re.split(r"[\s,;]+", first("o:verseOrder").lower())
    plays = {entry: _ordered(entry, names.get(_whole(entry), [])) for entry in set(entries) - silent}
    order = (part for entry in entries for part in plays.get(entry, ()))
    return _song(name, titles[0].text if titles else "", ", ".join(authors), first("o:ccliNo"), first("o:copyright"), first("o:key"),
                 parts, order)


# ---- SongPro ----
def read_songpro(text, name=""):
    """A song from a SongPro file."""
    attributes, sections, current = {}, [], None   # a section is [label, lines, whether anything is under its heading]
    if len(text) > TEXT_MOST:
        raise SongFormatError(f"That song is longer than {TEXT_MOST:,} characters.")
    for line in text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").split("\n"):
        stripped = line.strip()
        attribute = SONGPRO_ATTRIBUTE.match(line)
        if attribute:
            attributes.setdefault(attribute.group(1).lower(), attribute.group(2).strip())
            continue
        if stripped.startswith("#"):
            current = [_label(stripped.lstrip("#").strip()[:40]), [], False]
            sections.append(current)
            continue
        if stripped.startswith((">", "@")):
            continue   # a performance note, or an attribute with no value
        if stripped.startswith("|") or "-" in line and TABLATURE.fullmatch(line):
            if current:
                current[2] = True   # a measure line or tablature: played, not sung
            continue
        if not stripped and current is None:
            continue
        if current is None:
            current = ["Verse", [], False]
            sections.append(current)
        current[1].append(line)
        current[2] = current[2] or bool(stripped)
    # A heading with nothing under it, after one of the same name with words, sings that section again.
    parts, order, last, again = [], [], {}, False
    for at, (label, body, filled) in enumerate(sections):
        if INLINE.sub("", _anchor_chords(body, True)).strip():
            last[label.lower()] = at
            parts.append((at, label, body))
            order.append(at)
        elif not filled and label.lower() in last:
            order.append(last[label.lower()])
            again = True
    return _song(name, attributes.get("title"), attributes.get("artist") or attributes.get("author"), attributes.get("ccli"),
                 attributes.get("copyright"), attributes.get("key"), parts, order if again else (), chords=True)
