"""Read a ProPresenter 7 (and 19 to 21) presentation file (.pro) into a SHOWTIME song.

A .pro file is a protocol buffer. This reads only the fields a song needs, by number, following
the reverse-engineered schema at github.com/greyshirtguy/ProPresenter7-Proto (proto/presentation.proto,
cue.proto, action.proto, slide.proto, graphicsData.proto). Nothing is installed to do it:

  Presentation: name 3, selected_arrangement 10, arrangements 11, cue_groups 12, cues 13, ccli 14
  CueGroup: group 1 (uuid 1, name 2), cue_identifiers 2
  Arrangement: uuid 1, name 2, group_identifiers 3
  Cue: uuid 1, actions 10
  Action: slide 23 -> presentation 2 -> base_slide 1 -> elements 1 -> element 1 -> text 13 -> rtf_data 5
          communication 32 -> midi_command 5 (state 1, channel 2, note 3, intensity 4)
  CCLI: author 1, artist_credits 2, song_title 3, publisher 4, copyright_year 5, song_number 6
  UUID: string 1

Each group becomes a section, each of its slides a slide (a blank line between them), and the
chosen arrangement becomes the order. A MIDI note action on a group's first slide becomes that
section's cue.
"""
import re
import zlib
from urllib.parse import unquote

from presenter import PresenterError


def varint(data, at):
    shift = result = 0
    while True:
        if at >= len(data):
            raise PresenterError("This ProPresenter file ends early.")
        byte = data[at]
        at += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, at
        shift += 7
        if shift > 70:
            raise PresenterError("This ProPresenter file is not readable.")


def fields(data):
    """(number, value) for each field of one message; a length-delimited value is bytes."""
    at, out = 0, []
    while at < len(data):
        key, at = varint(data, at)
        number, kind = key >> 3, key & 7
        if kind == 0:
            value, at = varint(data, at)
        elif kind == 1:
            value, at = data[at:at + 8], at + 8
        elif kind == 2:
            size, at = varint(data, at)
            if at + size > len(data):
                raise PresenterError("This ProPresenter file ends early.")
            value, at = data[at:at + size], at + size
        elif kind == 5:
            value, at = data[at:at + 4], at + 4
        else:
            raise PresenterError("This is not a ProPresenter 7 presentation file.")
        out.append((number, value))
    return out


BLANK = "(blank)"   # a slide with no words; presenter.song_slides shows it as an empty slide


def first(message, number, default=None):
    return next((v for n, v in fields(message) if n == number), default)


def every(message, number):
    return [v for n, v in fields(message) if n == number]


def text_of(value):
    return value.decode("utf-8", "replace") if isinstance(value, (bytes, bytearray)) else ""


def uuid_of(message):
    return text_of(first(message, 1, b"")) if message else ""


SKIP = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "expandedcolortbl", "listtable", "listoverridetable", "rsidtbl",
        "generator", "xmlnstbl", "themedata", "colorschememapping", "latentstyles", "datastore", "header", "footer"}


def rtf_text(rtf):
    """The plain words of RTF as ProPresenter writes it: paragraphs, line breaks, escaped and
    Unicode characters. Formatting is dropped."""
    if isinstance(rtf, (bytes, bytearray)):
        rtf = rtf.decode("latin-1")
    if not rtf.startswith("{\\rtf"):
        return rtf.strip()
    out, stack, skipping, uc, i = [], [], False, 1, 0
    pending_skip = 0
    while i < len(rtf):
        c = rtf[i]
        if c == "{":
            stack.append((skipping, uc))
            i += 1
            continue
        if c == "}":
            skipping, uc = stack.pop() if stack else (False, 1)
            i += 1
            continue
        if c == "\\":
            m = re.match(r"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\(.)", rtf[i:], re.S)
            if not m:
                i += 1
                continue
            i += m.end()
            word, arg, hexa, symbol = m.group(1), m.group(2), m.group(3), m.group(4)
            if hexa:
                if pending_skip:
                    pending_skip -= 1
                elif not skipping:
                    out.append(bytes([int(hexa, 16)]).decode("cp1252", "replace"))
                continue
            if symbol:
                if symbol == "*":
                    skipping = True
                elif symbol in "\\{}" and not skipping:
                    out.append(symbol)
                elif symbol == "\n" and not skipping:
                    out.append("\n")
                elif symbol == "~" and not skipping:
                    out.append("\u00a0")
                continue
            if word in SKIP:
                skipping = True
            elif skipping:
                continue
            elif word in ("par", "line", "sect"):
                out.append("\n")
            elif word == "tab":
                out.append("\t")
            elif word == "uc" and arg:
                uc = int(arg)
            elif word == "u" and arg:
                code = int(arg)
                out.append(chr(code + 65536 if code < 0 else code))
                pending_skip = uc
            elif word in ("emdash", "endash"):
                out.append("\u2014" if word == "emdash" else "\u2013")
            elif word in ("lquote", "rquote"):
                out.append("\u2018" if word == "lquote" else "\u2019")
            elif word in ("ldblquote", "rdblquote"):
                out.append("\u201c" if word == "ldblquote" else "\u201d")
            continue
        if c in "\r\n":
            i += 1
            continue
        if pending_skip:
            pending_skip -= 1
        elif not skipping:
            out.append(c)
        i += 1
    # RTF writes a character past U+FFFF as two \\u escapes (a UTF-16 pair); join each pair into one
    # character, and replace a half pair, which UTF-8 cannot hold
    text = "".join(out).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    lines = [line.strip() for line in text.replace("\u2028", "\n").split("\n")]
    return "\n".join(line for line in lines if line).strip()


def slide_text(action):
    slide = first(action, 23)
    if slide is None:
        return None
    presentation = first(slide, 2)
    if presentation is None:
        return None
    base = first(presentation, 1)
    if base is None:
        return ""
    texts = []
    for element in every(base, 1):
        graphic = first(element, 1)
        text = first(graphic, 13) if graphic else None
        rtf = first(text, 5) if text else None
        if rtf:
            words = rtf_text(rtf)
            if words:
                texts.append(words)
    return "\n".join(texts)


def midi_cue(action):
    communication = first(action, 32)
    command = first(communication, 5) if communication else None
    if command is None:
        return None
    values = dict(fields(command))
    if values.get(1, 0) != 0:   # a note off
        return None
    channel = values.get(2, 1)
    return {"channel": min(16, max(1, channel if channel >= 1 else channel + 1)),
            "note": min(127, values.get(3, 0)), "velocity": min(127, max(1, values.get(4, 127)))}


MEDIA_END = re.compile(r"([^/\\]+\.(?:jpe?g|png|gif|webp|mp4|mov|m4v|webm))$", re.I)


def media_name(message, depth=0):
    """The file name of the first picture or video a slide's message points to, wherever in it the
    path is (a fill, a media action, a background). Only the name is kept, never the path."""
    if depth > 14:
        return None
    try:
        found = fields(message)
    except (IndexError, ValueError, PresenterError):
        return None
    for _, value in found:
        if not isinstance(value, (bytes, bytearray)) or not value:
            continue
        try:
            text = bytes(value).decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is not None and text.isprintable():
            match = MEDIA_END.search(unquote(text.strip()))
            if match:
                return match.group(1)
            continue
        inner = media_name(value, depth + 1)
        if inner:
            return inner
    return None


def read_cues(message):
    """uuid -> (words, MIDI cue, picture or video file name) for every slide of a presentation."""
    cues = {}
    for cue in every(message, 13):
        uuid = uuid_of(first(cue, 1))
        texts, midi, media = [], None, None
        for action in every(cue, 10):
            words = slide_text(action)
            if words is not None:
                texts.append(words)
            midi = midi or midi_cue(action)
            media = media or media_name(action)
        cues[uuid] = ("\n".join(t for t in texts if t), midi, media)
    return cues


def read_pro(data, name=""):
    """A song (as presenter.check_song wants it) from the bytes of a .pro file."""
    try:
        top = fields(data)
    except (IndexError, ValueError) as error:
        raise PresenterError("This is not a ProPresenter presentation file.") from error
    message = data
    title = text_of(first(message, 3, b"")).strip() or re.sub(r"\.pro$", "", name, flags=re.I) or "Untitled"
    cues = read_cues(message)
    sections, labels_by_group, used = [], {}, {}
    for cue_group in every(message, 12):
        group = first(cue_group, 1)
        label = text_of(first(group, 2, b"")).strip() if group else ""
        label = label or "Slide"
        key = label.lower()
        used[key] = used.get(key, 0) + 1
        if used[key] > 1:
            label = f"{label} ({used[key]})"
        slides = [cues.get(uuid_of(identifier), ("", None, None))[:2] for identifier in every(cue_group, 2)]
        if not slides:
            continue
        labels_by_group[uuid_of(first(group, 1))] = label
        # Every slide keeps its place, a blank one included, so the words clear where ProPresenter
        # cleared them, and each MIDI action stays on the slide it was on.
        later = {str(n): c for n, (_, c) in enumerate(slides) if n and c}
        sections.append({"label": label, "text": "\n\n".join(text.strip() or BLANK for text, _ in slides),
                         "cue": slides[0][1], **({"cues": later} if later else {})})
    if not sections and top:
        raise PresenterError("No slides were found in this ProPresenter file.")
    order = ""
    chosen = uuid_of(first(message, 10))
    for arrangement in every(message, 11):
        if uuid_of(first(arrangement, 1)) == chosen or not chosen:
            names = [labels_by_group.get(uuid_of(g)) for g in every(arrangement, 3)]
            order = ", ".join(n for n in names if n)
            break
    ccli = first(message, 14)
    author = copyright_ = number = ""
    if ccli:
        info = dict(fields(ccli))
        author = text_of(info.get(1, b"")) or text_of(info.get(2, b""))
        publisher, year = text_of(info.get(4, b"")), info.get(5, 0)
        copyright_ = " ".join(str(p) for p in (year or "", publisher) if p)
        number = str(info.get(6, "") or "")
        title = text_of(info.get(3, b"")).strip() or title
    return {"title": title[:120], "author": author[:200], "ccli": number if number.isdigit() else "", "copyright": copyright_[:300],
            "order": order, "lines": -1, "sections": [s for s in sections if s["text"] or s["label"]]}


def read_deck(data, name=""):
    """A presentation as one service item: each slide's words, its picture or video by file name,
    and its MIDI cue, in the order the chosen arrangement plays (or the groups as they stand)."""
    try:
        fields(data)
    except (IndexError, ValueError) as error:
        raise PresenterError("This is not a ProPresenter presentation file.") from error
    title = text_of(first(data, 3, b"")).strip() or re.sub(r"\.pro$", "", name, flags=re.I) or "ProPresenter"
    cues = read_cues(data)
    groups = {}
    played = []
    for cue_group in every(data, 12):
        group = first(cue_group, 1)
        label = text_of(first(group, 2, b"")).strip() if group else ""
        slides = [uuid_of(identifier) for identifier in every(cue_group, 2)]
        groups[uuid_of(first(group, 1)) if group else ""] = (label, slides)
        played.append((label, slides))
    chosen = uuid_of(first(data, 10))
    for arrangement in every(data, 11):
        if chosen and uuid_of(first(arrangement, 1)) == chosen:
            order = [groups[uuid_of(g)] for g in every(arrangement, 3) if uuid_of(g) in groups]
            if order:
                played = order
            break
    slides = []
    for label, uuids in played:
        for n, uuid in enumerate(uuids):
            words, midi, media = cues.get(uuid, ("", None, None))
            slides.append({"title": (label or "Slide")[:120] if n == 0 else "", "text": words, "file": media, "cue": midi})
    if not slides:
        raise PresenterError("No slides were found in this ProPresenter file.")
    return {"title": title[:120], "slides": slides}


PRO_MOST = 8 * 1024 * 1024
BUNDLE_FILES_MOST = 500


def bundle_entries(handle):
    """name -> function that reads that file, for each file in a .probundle (a zip). Only the file
    name is kept: ProPresenter stores whole paths from the Mac that made it. ProPresenter writes a
    zip64 record that Python's zipfile refuses, so the local headers are read directly when it does."""
    import zipfile
    entries = {}
    try:
        handle.seek(0)
        bundle = zipfile.ZipFile(handle)
        for info in bundle.infolist()[:BUNDLE_FILES_MOST]:
            base = _base(info.filename)
            if base and not info.is_dir():
                entries[base] = (info.file_size, lambda info=info: bundle.read(info))
        return entries
    except zipfile.BadZipFile:
        pass
    import struct
    handle.seek(0)
    while len(entries) < BUNDLE_FILES_MOST:
        head = handle.read(30)
        if len(head) < 30 or head[:4] != b"PK\x03\x04":
            break
        _, _, flags, method, _, _, _, packed, size, name_length, extra_length = struct.unpack("<4sHHHHHIIIHH", head)
        name = handle.read(name_length).decode("utf-8", "replace")
        extra = handle.read(extra_length)
        at = 0
        while at + 4 <= len(extra):
            kind, length = struct.unpack("<HH", extra[at:at + 4])
            if kind == 1:   # zip64: the real sizes
                values = extra[at + 4:at + 4 + length]
                wide = [struct.unpack("<Q", values[i:i + 8])[0] for i in range(0, len(values) - 7, 8)]
                if size == 0xFFFFFFFF and wide:
                    size = wide.pop(0)
                if packed == 0xFFFFFFFF and wide:
                    packed = wide.pop(0)
            at += 4 + length
        if flags & 8 and packed == 0:
            raise PresenterError("This bundle was written in a way SHOWTIME cannot read yet.")
        start = handle.tell()
        base = _base(name)
        if base and not name.endswith("/"):
            entries[base] = (size, lambda start=start, packed=packed, method=method, size=size: _inflate(handle, start, packed, method, size))
        handle.seek(start + packed)
        if flags & 8:
            mark = handle.read(4)
            handle.seek(handle.tell() + (12 if mark == b"PK\x07\x08" else 8))
    if not entries:
        raise PresenterError("This is not a ProPresenter bundle.")
    return entries


def _base(name):
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    if not base or base.startswith(".") or "__MACOSX/" in name:
        return ""
    return base


def _inflate(handle, start, packed, method, size):
    handle.seek(start)
    data = handle.read(packed)
    if method == 0:
        return data
    if method == 8:
        out = zlib.decompressobj(-15).decompress(data, size + 1)
        if len(out) > size:
            raise PresenterError("A file in this bundle is not the size it says.")
        return out
    raise PresenterError("A file in this bundle is packed in a way SHOWTIME cannot read.")


def bundle_presentation(entries):
    """The bytes and name of the presentation (.pro) in a bundle."""
    found = [(size, name) for name, (size, _) in entries.items() if name.lower().endswith(".pro")]
    if not found:
        raise PresenterError("There is no presentation (.pro) in this bundle.")
    size, name = max(found)
    if size > PRO_MOST:
        raise PresenterError("The presentation in this bundle is too big.")
    return entries[name][1](), name


def read_bundle(data, name=""):
    """The song in a small .probundle (a zip of a .pro and the media it uses)."""
    import io
    inner, inner_name = bundle_presentation(bundle_entries(io.BytesIO(data)))
    return read_pro(inner, inner_name)
