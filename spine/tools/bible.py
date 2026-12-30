"""Bibles for the presenter: reading a translation file, finding a passage, and hearing a reference.

SHOWTIME ships no Bible text. A church imports the translations it may show, as a Zefania XML
file, an OSIS XML file, or SHOWTIME's own JSON ({"name", "abbreviation", "books": {"John": {"3":
{"16": "For God so loved..."}}}}). Public-domain translations such as the World English Bible
and the King James Version are free to download in these forms.

A reference is written ("John 3:16-18", "1 Cor 13:4–7", "Psalm 23") or spoken ("John chapter
three verse sixteen", "first Corinthians thirteen four through seven"). find_spoken reads the
spoken forms out of a transcript line, so the presenter can offer a passage the preacher names."""
import json
import re
import xml.etree.ElementTree as ET

BIBLE_FILE_MOST = 40 * 1024 * 1024

# The 66 books: (name, OSIS id, other names people write or say). Zefania numbers them 1 to 66 in this order.
BOOKS = [
    ("Genesis", "Gen", ["gen", "ge", "gn"]), ("Exodus", "Exod", ["exod", "exo", "ex"]), ("Leviticus", "Lev", ["lev", "lv"]),
    ("Numbers", "Num", ["num", "nm", "nu"]), ("Deuteronomy", "Deut", ["deut", "deu", "dt"]), ("Joshua", "Josh", ["josh", "jos"]),
    ("Judges", "Judg", ["judg", "jdg", "jdgs", "jg"]), ("Ruth", "Ruth", ["ru", "rth"]), ("1 Samuel", "1Sam", ["1 sam", "1sa", "1 sa"]),
    ("2 Samuel", "2Sam", ["2 sam", "2sa", "2 sa"]), ("1 Kings", "1Kgs", ["1 kgs", "1 ki", "1ki"]), ("2 Kings", "2Kgs", ["2 kgs", "2 ki", "2ki"]),
    ("1 Chronicles", "1Chr", ["1 chr", "1 chron", "1ch"]), ("2 Chronicles", "2Chr", ["2 chr", "2 chron", "2ch"]),
    ("Ezra", "Ezra", ["ezr"]), ("Nehemiah", "Neh", ["neh", "ne"]), ("Esther", "Esth", ["esth", "est"]), ("Job", "Job", ["jb"]),
    ("Psalms", "Ps", ["psalm", "ps", "psa", "pss"]), ("Proverbs", "Prov", ["prov", "pro", "prv", "pr"]),
    ("Ecclesiastes", "Eccl", ["eccl", "eccles", "ecc", "qoh"]), ("Song of Solomon", "Song", ["song of songs", "song of sol", "song", "sos", "canticles"]),
    ("Isaiah", "Isa", ["isa", "is"]), ("Jeremiah", "Jer", ["jer", "je"]), ("Lamentations", "Lam", ["lam", "la"]),
    ("Ezekiel", "Ezek", ["ezek", "eze", "ezk"]), ("Daniel", "Dan", ["dan", "dn", "da"]), ("Hosea", "Hos", ["hos", "ho"]),
    ("Joel", "Joel", ["jl"]), ("Amos", "Amos", ["am"]), ("Obadiah", "Obad", ["obad", "ob"]), ("Jonah", "Jonah", ["jon", "jnh"]),
    ("Micah", "Mic", ["mic", "mi"]), ("Nahum", "Nah", ["nah", "na"]), ("Habakkuk", "Hab", ["hab"]), ("Zephaniah", "Zeph", ["zeph", "zep"]),
    ("Haggai", "Hag", ["hag", "hg"]), ("Zechariah", "Zech", ["zech", "zec"]), ("Malachi", "Mal", ["mal"]),
    ("Matthew", "Matt", ["matt", "mat", "mt"]), ("Mark", "Mark", ["mrk", "mk", "mr"]), ("Luke", "Luke", ["luk", "lk"]),
    ("John", "John", ["jn", "jhn", "joh"]), ("Acts", "Acts", ["act", "ac"]), ("Romans", "Rom", ["rom", "ro", "rm"]),
    ("1 Corinthians", "1Cor", ["1 cor", "1co", "1 co"]), ("2 Corinthians", "2Cor", ["2 cor", "2co", "2 co"]),
    ("Galatians", "Gal", ["gal", "ga"]), ("Ephesians", "Eph", ["eph", "ephes"]), ("Philippians", "Phil", ["phil", "phlp", "php", "pp"]),
    ("Colossians", "Col", ["col", "co"]), ("1 Thessalonians", "1Thess", ["1 thess", "1 thes", "1th"]),
    ("2 Thessalonians", "2Thess", ["2 thess", "2 thes", "2th"]), ("1 Timothy", "1Tim", ["1 tim", "1ti"]), ("2 Timothy", "2Tim", ["2 tim", "2ti"]),
    ("Titus", "Titus", ["tit"]), ("Philemon", "Phlm", ["philem", "phlm", "phm"]), ("Hebrews", "Heb", ["heb"]),
    ("James", "Jas", ["jas", "jm"]), ("1 Peter", "1Pet", ["1 pet", "1pe", "1 pe", "1 pt"]), ("2 Peter", "2Pet", ["2 pet", "2pe", "2 pe", "2 pt"]),
    ("1 John", "1John", ["1 jn", "1jn", "1 jhn"]), ("2 John", "2John", ["2 jn", "2jn"]), ("3 John", "3John", ["3 jn", "3jn"]),
    ("Jude", "Jude", ["jud"]), ("Revelation", "Rev", ["rev", "re", "revelations", "the revelation"]),
]
BOOK_NAMES = [b[0] for b in BOOKS]
OSIS = {b[1].lower(): b[0] for b in BOOKS}
ORDINALS = {"1": ["1", "1st", "i", "first", "one"], "2": ["2", "2nd", "ii", "second", "two"], "3": ["3", "3rd", "iii", "third", "three"]}
VERSE_MOST = 10_000   # letters; far past any verse, and joined verses fit
ONE_CHAPTER = {"Obadiah", "Philemon", "2 John", "3 John", "Jude"}   # "Jude 5" is a verse


class BibleError(ValueError):
    pass


def _flat(text):
    return re.sub(r"[\s.]+", " ", text.lower()).strip()


def _book_aliases():
    """Every way to name a book, flattened, longest first, mapped to the book's name."""
    aliases = {}
    for name, osis, others in BOOKS:
        names = {name.lower(), osis.lower()} | set(others)
        for alias in list(names):
            number = re.match(r"^([123])\s*(.*)$", alias)
            if number:
                for spoken in ORDINALS[number.group(1)]:
                    names.add(f"{spoken} {number.group(2)}")
                    if spoken.isdigit():
                        names.add(f"{spoken}{number.group(2)}")
        for alias in names:
            aliases.setdefault(_flat(alias), name)
    return dict(sorted(aliases.items(), key=lambda kv: -len(kv[0])))


ALIASES = _book_aliases()
BOOK_PATTERN = "|".join(re.escape(a).replace(r"\ ", r"\s*") for a in ALIASES)
TO = r"\s*(?:[-‐‑‒–—−]|to\b|through\b)\s*"
WRITTEN = re.compile(r"(" + BOOK_PATTERN + r")\.?\s*(\d{1,3})(?:(?:\s*[:.]\s*|\s+)(\d{1,3})(?:" + TO + r"(?:(\d{1,3})\s*[:.]\s*)?(\d{1,3}))?)?", re.I)
LISTED = re.compile(r"(?:" + BOOK_PATTERN + r")\.?\s*\d{1,3}\s*[:.]\s*\d{1,3}(?:[a-d]\b|.*[,;&]).*", re.I)   # "John 3:16a", "John 3:16, 18"
ONLY_VERSES = re.compile(r"(" + BOOK_PATTERN + r")\.?(?:\s*(\d{1,3})(?:" + TO + r"(\d{1,3}))?)?", re.I)   # in a book of one chapter


def book_of(text):
    return ALIASES.get(_flat(text))


def reference_text(ref):
    """"John 3:16-18", "Psalms 23", "John 3:16"."""
    book = "Psalm" if ref["book"] == "Psalms" else ref["book"]
    out = f"{book} {ref['chapter']}"
    if ref.get("verse"):
        out += f":{ref['verse']}"
        if ref.get("to") and ref["to"] != ref["verse"]:
            out += f"-{ref['to']}"
    return out


def parse_reference(text):
    """A written reference as {"book", "chapter", "verse", "to"} (verse 0 means the whole chapter)."""
    if not isinstance(text, str) or len(text) > 80:
        raise BibleError("Write a passage like John 3:16-18.")
    match, only = WRITTEN.fullmatch(text.strip()), ONLY_VERSES.fullmatch(text.strip())
    if only and book_of(only.group(1)) in ONE_CHAPTER:
        verse = int(only.group(2) or 1)
        to = int(only.group(3) or verse)
        if not 1 <= verse <= to:
            raise BibleError("The verses of that passage run backwards." if verse else "Verses start at 1.")
        whole = to == 1   # "Jude", or "Jude 1", its only chapter
        return {"book": book_of(only.group(1)), "chapter": 1, "verse": 0 if whole else verse, "to": 0 if whole else to}
    if not match and LISTED.fullmatch(text.strip()):
        raise BibleError("Add one run of verses at a time, like John 3:16-18, with no letters. Add other verses as their own passage.")
    if not match:
        raise BibleError(f'"{text.strip()}" is not a passage SHOWTIME knows. Write it like John 3:16-18 or Psalm 23.')
    book = book_of(match.group(1))
    chapter, verse = int(match.group(2)), int(match.group(3) or 0)
    if match.group(4) and int(match.group(4)) != chapter:
        raise BibleError("A passage stays in one chapter. Add the next chapter as its own passage.")
    to = int(match.group(5) or verse)
    if chapter < 1 or match.group(3) and verse < 1:
        raise BibleError("Chapters and verses start at 1.")
    if to < verse:
        raise BibleError("The verses of that passage run backwards.")
    return {"book": book, "chapter": chapter, "verse": verse, "to": to}


# ---- spoken references ----
UNITS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                    "fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * n for n, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
NUMBER_WORD = r"(?:" + "|".join(sorted([w for w in UNITS if w != "zero"] + list(TENS) + ["hundred"], key=len, reverse=True)) + r")"
OH = r"(?:oh|o|zero)(?=[\s-]+(?:one|two|three|four|five|six|seven|eight|nine)\b)"   # "one oh five"


def _numbers(words, hundreds=False):
    """The numbers said in a row: "twenty three" -> [23], "twelve one two" -> [12, 1, 2]. With hundreds, "one
    nineteen" is 119, as Psalms and the verses of Psalm 119 are said."""
    words = [w for w in re.split(r"[\s-]+", (words or "").lower()) if w and w != "and"]
    found, at = [], 0

    def below_hundred(at):
        """(number, words used) of a number under 100 at this word, or (0, 0)."""
        word, after = (words[at:at + 2] + ["", ""])[:2]
        if word in TENS:
            return (TENS[word] + UNITS[after], 2) if 1 <= UNITS.get(after, 0) <= 9 else (TENS[word], 1)
        return (UNITS[word], 1) if UNITS.get(word) else (0, 0)

    while at < len(words):
        if words[at].isdigit():
            found.append(int(words[at]))
            at += 1
            continue
        number, used = below_hundred(at) if words[at] != "hundred" else (1, 0)
        at += used
        if words[at:at + 1] == ["hundred"] and number < 10:
            more, used = below_hundred(at + 1)
            number, at = number * 100 + more, at + 1 + used
        elif number == 1 and words[at:at + 1] and words[at] in ("oh", "o", "zero"):
            more, used = below_hundred(at + 1)
            number, at = 100 + more, at + 1 + used
        elif number == 1 and hundreds and below_hundred(at)[0] >= 10:
            more, used = below_hundred(at)
            number, at = 100 + more, at + used
        elif not used:
            at += 1   # a word that starts no number
            continue
        found.append(number)
    return found


def _spoken_aliases():
    names = {}
    for name, _, others in BOOKS:
        said = {name.lower()} | {o for o in others if " " in o and not re.match(r"^[123]", o)}
        if name == "Psalms":
            said.add("psalm")
        if name == "Revelation":
            said.add("revelations")
        for alias in list(said):
            number = re.match(r"^([123]) (.*)$", alias)
            if number:
                said.discard(alias)
                said.update(f"{w} {number.group(2)}" for w in ORDINALS[number.group(1)])
        for alias in said:
            names[_flat(alias)] = name
    return names


SPOKEN_ALIASES = _spoken_aliases()
SPOKEN_PATTERN = "|".join(re.escape(a).replace(r"\ ", r"\s+") for a in sorted(SPOKEN_ALIASES, key=len, reverse=True))
WORDS = r"(?:" + NUMBER_WORD + r"|" + OH + r")"
NUM = r"(?:\d{1,3}|" + NUMBER_WORD + r"(?:(?:(?<=hundred)\s+and\s+|[\s-]+)" + WORDS + r")*)"
SPOKEN = re.compile(
    r"(?<![\w])(?<!check )(" + SPOKEN_PATTERN + r")\s+(chapter\s+|verses?\s+)?(" + NUM + r")"
    r"(?:(\s*[,:.]?\s*(?:(?:and|beginning|starting|reading|from|at|in|with)\s+){0,3}verses?\s+|\s*(?:,|:|v\.)?\s*)(" + NUM + r"))?"
    r"(?:\s*(through|thru|to|and|-|–)\s*(?:verse\s+)?(" + NUM + r"))?(?![\w])(?!\s*(?:[ap]\.?m\b|o'clock))", re.I)


def find_spoken(line):
    """The passages named in a line of transcript, each {"book", "chapter", "verse", "to", "ref", "heard"}."""
    found = []
    if not isinstance(line, str):
        return found
    line = re.sub(r"\s+", " ", line[:2000])
    for match in SPOKEN.finditer(line):
        book = SPOKEN_ALIASES.get(_flat(match.group(1)))
        if not book:
            continue
        first, between, heard = (match.group(2) or "").strip().lower(), match.group(4) or "", match.group(0).strip()
        psalm = book == "Psalms"
        said = _numbers(match.group(3), psalm)
        if len(said) > 1 and re.search(r"\sone$", heard, re.I) and re.match(r"\s+of\b", line[match.end():]):
            said.pop()   # "Romans chapter eight, one of the greatest"
            heard = heard[:-4]
        if match.group(5):
            verses = _numbers(match.group(5), psalm and said[-1:] == [119])
            if psalm and said == [1] and not between.strip() and verses and 6 < verses[0] <= 50:
                said = [100 + verses[0]]   # "Psalm 1 21": Psalm 1 has six verses
            else:
                said += verses
        if not said:
            continue
        if first.startswith("verse") or book in ONE_CHAPTER and len(said) == 1 and first != "chapter":   # "Jude verse 5", "Philemon 6"
            if book not in ONE_CHAPTER:   # "John verse 16" names no chapter
                continue
            said.insert(0, 1)
        chapter, verse = said[0], said[1] if len(said) > 1 else 0
        if not 1 <= chapter <= 150 or book in ONE_CHAPTER and chapter != 1:
            continue
        to = verse
        for number in said[2:]:   # "twelve one two" is verses 1 and 2; "eight five nine" is not a run
            if number != to + 1:
                break
            to = number
        end = _numbers(match.group(7), psalm and chapter == 119)
        if verse and end and (end[0] == to + 1 if match.group(6).lower() == "and" else end[0] > to):
            to = end[0]
        # A bare book and number in speech ("Mark two") is too often not a passage; a whole chapter
        # needs the word chapter, except a Psalm ("Psalm twenty three").
        if not verse and not psalm and first != "chapter":
            continue
        ref = {"book": book, "chapter": chapter, "verse": verse, "to": to}
        ref["ref"], ref["heard"] = reference_text(ref), heard
        found.append(ref)
    return found


# ---- translation files ----
def _book_from_number(value):
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return BOOK_NAMES[n - 1] if 1 <= n <= 66 else None


def _local(element):
    return element.tag.rsplit("}", 1)[-1].lower()


UNSAID = {"note", "title", "caption", "xref", "remark", "head", "speaker", "rdg", "reference", "sup"}   # not verse words
BREAKS = {"br", "l", "lb", "lg", "p", "div", "item", "cell", "row", "head", "title", "speaker"}      # words on either side are apart


def _walk(root):
    """The words under root in order, as ("words", text), with ("open", element) and ("close", element) around
    each part. Without recursion, so deep nesting is read."""
    stack = [root]
    while stack:
        part = stack.pop()
        if isinstance(part, tuple):
            yield part
            continue
        local = _local(part)
        if local in UNSAID:
            if local in BREAKS:
                yield "words", " "
            continue
        yield "open", part
        inside = [("words", " " if local in BREAKS else ""), ("words", part.text or "")]
        for child in part:
            inside += [child, ("words", child.tail or "")]
        stack.extend(reversed(inside + [("words", " " if local in BREAKS else ""), ("close", part)]))


def _keep_verse(books, book, chapter, verse, text, last=None):
    """Add words to a verse. "16a" and "16b" are both verse 16; "17-18" is two verses the translation joins.
    A verse with no number is left out."""
    chapter = re.match(r"[0-9]{1,3}(?![0-9])", (chapter or "").strip())
    verse = re.match(r"([0-9]{1,3})(?![0-9])(?:[a-z]?\s*[-–,/]\s*([0-9]{1,3})(?![0-9]))?", (verse or "").strip())
    text = re.sub(r"\s+", " ", text).strip()
    if chapter and verse and text:
        first, last = int(verse[1]), int(last or verse[2] or verse[1])
        key = f"{first}-{last}" if last > first else str(first)
        books.setdefault(book, {}).setdefault(str(int(chapter[0])), {}).setdefault(key, []).append(text)


def _decode(data):
    """A file's letters: UTF-16 with its mark, UTF-8, the encoding its XML line names, else Windows letters."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    named = re.match(rb"\s*<\?xml[^>]{0,200}?encoding=[\"']([\w.-]+)", data)
    for encoding in ("utf-8-sig", named.group(1).decode("ascii", "replace") if named else "cp1252", "cp1252"):
        try:
            return data.decode(encoding)
        except (UnicodeError, LookupError):
            continue
    return data.decode("latin-1")


def read_bible(name, data):
    """A translation {"name", "abbreviation", "books": {book: {chapter: {verse: text}}}} from file bytes."""
    if len(data) > BIBLE_FILE_MOST:
        raise BibleError("That Bible file is too big.")
    text = _decode(data)
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            raw = json.loads(stripped)
        except (ValueError, RecursionError) as error:
            raise BibleError(f"That Bible file is not valid JSON ({error}).") from None
        return _checked(raw.get("name"), raw.get("abbreviation"), raw.get("books"), name)
    if not stripped.startswith("<"):
        raise BibleError("Import a Bible as Zefania XML, OSIS XML or SHOWTIME JSON.")
    if re.search(r"<!ENTITY", text, re.I):
        raise BibleError("That Bible file declares entities, which a Bible file never needs.")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as error:
        raise BibleError(f"That Bible file is not well-formed XML ({error}).") from None
    tag = _local(root)
    books = {}
    if tag == "xmlbible":
        for book in root.iter():
            if _local(book) != "biblebook":
                continue
            book_name = _book_from_number(book.get("bnumber")) or book_of(book.get("bname") or "")
            if not book_name:
                continue
            for chapter in book:
                if _local(chapter) != "chapter":
                    continue
                for verse in chapter:
                    if _local(verse) == "vers":
                        _keep_verse(books, book_name, chapter.get("cnumber"), verse.get("vnumber"), "".join(part for kind, part in _walk(verse) if kind == "words"))
        info = next((e for e in root.iter() if _local(e) == "identifier"), None)
        return _checked(root.get("biblename"), info.text if info is not None else "", books, name)
    if tag == "osis":
        title = next((e.text.strip() for e in root.iter() if _local(e) == "title" and e.text and e.text.strip()), "")
        abbreviation = next((e.get("osisIDWork") for e in root.iter() if _local(e) == "osistext"), "")
        # OSIS verses are either containers (<verse osisID="John.3.16">words</verse>) or milestones
        # (<verse sID=.../> words <verse eID=.../>). Walk the text in order and give each piece to the open verse.
        current, outer, pieces = None, [], {}
        for kind, part in _walk(root):
            if kind == "words":
                if current and part:
                    pieces.setdefault(current, []).append(part)
            elif _local(part) != "verse":
                continue
            elif part.get("eID"):
                current = None
            elif part.get("sID"):   # stays open after its own mark
                current = part.get("osisID") or part.get("sID")
            elif kind == "open":
                outer.append(current)
                current = part.get("osisID")
            else:
                current = outer.pop()
        for osis_id, parts in pieces.items():
            ids = [m for m in (re.match(r"(?:[^\s:]+:)?([1-3]?[A-Za-z]+)\.(\d+)\.(\d+)", i) for i in osis_id.split()) if m]   # maybe "KJV:" before, "!a" after
            if ids and ids[0][1].lower() in OSIS:
                joined = [m[3] for m in ids if (m[1], m[2]) == (ids[0][1], ids[0][2])]   # "John.3.17 John.3.18" is both verses
                _keep_verse(books, OSIS[ids[0][1].lower()], ids[0][2], ids[0][3], "".join(parts), joined[-1])
        return _checked(title, abbreviation, books, name)
    raise BibleError("Import a Bible as Zefania XML, OSIS XML or SHOWTIME JSON.")


def _clean(text):
    """Text that can be saved: "" when it is not text, and no half letters, which JSON can hold and a file cannot."""
    return text.encode("utf-8", "replace").decode("utf-8").strip() if isinstance(text, str) else ""


def _checked(title, abbreviation, books, file_name):
    if not isinstance(books, dict) or not books:
        raise BibleError("No verses were found in that Bible file.")
    clean = {}
    for book, chapters in books.items():
        name = book if book in BOOK_NAMES else book_of(str(book))
        if not name or not isinstance(chapters, dict):
            continue
        for chapter, verses in chapters.items():
            if not isinstance(verses, dict):
                continue
            for verse, words in verses.items():
                words = _clean(" ".join(words) if isinstance(words, list) and all(isinstance(w, str) for w in words) else words)
                number = re.fullmatch(r"([0-9]{1,3})(?:-([0-9]{1,3}))?", verse)
                if words and number and re.fullmatch(r"[0-9]{1,3}", chapter):
                    key = "-".join(str(int(n)) for n in number.groups() if n)
                    clean.setdefault(name, {}).setdefault(str(int(chapter)), {})[key] = words[:VERSE_MOST]
    if not clean:
        raise BibleError("No verses were found in that Bible file.")
    stem = re.sub(r"\.(xml|json|osis)$", "", file_name or "", flags=re.I)
    title = _clean(title) or _clean(stem) or "Bible"
    abbreviation = re.sub(r"[^\w-]", "", abbreviation if isinstance(abbreviation, str) else "")[:12] or "".join(w[0] for w in title.split()[:4]).upper()
    return {"name": title[:80], "abbreviation": abbreviation, "books": clean}


def expand_joined(translations, ref):
    """Include whole joined verses, even when the other edition joins a different pair."""
    if not ref["verse"]:
        return ref
    chapter = dict(ref, verse=0)
    ranges = sorted((first, last) for text in translations
                    for first, last, _ in passage(text, chapter) if first < last)
    # Coalesce overlaps before intersecting the request so expansion works in both directions.
    merged = []
    for first, last in ranges:
        if merged and first <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], last))
        else:
            merged.append((first, last))
    start, end = ref["verse"], ref["to"]
    for first, last in merged:
        if first <= end and last >= start:
            start, end = min(start, first), max(end, last)
    return dict(ref, verse=start, to=end)


def passage(bible, ref):
    """The verses of a passage in one translation: [(first, last, words)]. First and last differ where the
    translation joins verses, and asking for either brings both."""
    chapter = (bible.get("books", {}).get(ref["book"]) or {}).get(str(ref["chapter"])) or {}
    verses = []
    for key, words in chapter.items():
        first, _, last = key.partition("-")
        verses.append((int(first), int(last or first), words))
    first, last = (ref["verse"], ref["to"] or ref["verse"]) if ref.get("verse") else (0, 999)
    return sorted(v for v in verses if v[0] <= last and v[1] >= first)
