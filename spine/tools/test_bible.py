#!/usr/bin/env python3
"""Checks tools/bible.py: written and spoken references, and reading Zefania, OSIS and JSON Bibles.
The Bible text here is made up for the test. Exits 1 on any failure.

Run: python3 tools/test_bible.py
"""
import json
import sys
import time

import bible as B

failures = []


def check(ok, message):
    print(("ok    " if ok else "FAIL  ") + message)
    if not ok:
        failures.append(message)


def refused(run, *words):
    try:
        run()
    except B.BibleError as error:
        return all(w.lower() in str(error).lower() for w in words)
    return False


def written():
    cases = {"John 3:16-18": "John 3:16-18", "1 Cor 13:4–7": "1 Corinthians 13:4-7", "Psalm 23": "Psalm 23",
             "Jn 3.16": "John 3:16", "Song of Songs 2:1": "Song of Solomon 2:1", "ps 119:105": "Psalm 119:105",
             "Rev 21:4": "Revelation 21:4", "2 Tim 3:16 - 17": "2 Timothy 3:16-17", "1John 4:8": "1 John 4:8",
             "1st John 4:8": "1 John 4:8", "Jude 5": "Jude 1:5", "Obadiah 3-4": "Obadiah 1:3-4", "3 John 1:4": "3 John 1:4", "Jude": "Jude 1", "Philemon 1": "Philemon 1",
             "John 3 16": "John 3:16", "John 3:16 to 18": "John 3:16-18", "John 3:16\u201118": "John 3:16-18", "John 3:16\u221218": "John 3:16-18",
             "1 Pt 5:7": "1 Peter 5:7", "Phlp 4:13": "Philippians 4:13", "Eccles 3:1": "Ecclesiastes 3:1", "Jdgs 4": "Judges 4", "Song of Sol. 2": "Song of Solomon 2"}
    for text, want in cases.items():
        got = B.reference_text(B.parse_reference(text))
        check(got == want, f'"{text}" reads as {want} (got {got})')
    check(B.parse_reference("Psalm 23")["verse"] == 0, "a reference with no verse is the whole chapter")
    check(refused(lambda: B.parse_reference("Hezekiah 3:1"), "not a passage"), "a book that is not in the Bible is refused")
    check(refused(lambda: B.parse_reference("John 3:18-16"), "backwards"), "verses running backwards are refused")
    check(refused(lambda: B.parse_reference("John 3:0"), "start at 1") and refused(lambda: B.parse_reference("John 0:1"), "start at 1"), "chapter 0 and verse 0 are refused")
    for text in ("John 3:16a", "John 3:16,18", "John 3:16-17, 19"):
        check(refused(lambda: B.parse_reference(text), "one run of verses"), f"{text} is refused, saying how to add it")
    check(refused(lambda: B.parse_reference("John"), "not a passage"), "a book alone is refused when it has more than one chapter")
    check(refused(lambda: B.parse_reference("John 3:16-4:2"), "one chapter"), "a passage across chapters is refused with what to do")


def spoken():
    cases = {
        "turn with me to John chapter three verse sixteen": ["John 3:16"],
        "John 3:16 says": ["John 3:16"],
        "first Corinthians thirteen four through seven": ["1 Corinthians 13:4-7"],
        "Psalm twenty three": ["Psalm 23"],
        "Psalm one hundred nineteen verse one hundred five": ["Psalm 119:105"],
        "Romans 8 28 and we know": ["Romans 8:28"],
        "Romans 8:28 to 30": ["Romans 8:28-30"],
        "in Mark chapter 2": ["Mark 2"],
        "Second Timothy 3:16-17": ["2 Timothy 3:16-17"],
        "Hebrews eleven one": ["Hebrews 11:1"],
        "the book of Acts two forty two": ["Acts 2:42"],
        "John three sixteen and seventeen": ["John 3:16-17"],
        "read John 1:1 and then Genesis 1:1": ["John 1:1", "Genesis 1:1"],
        "1st John 4:8": ["1 John 4:8"],
        "2nd Timothy 3:16": ["2 Timothy 3:16"],
        "Jude verse 5": ["Jude 1:5"],
        "Philemon 6": ["Philemon 1:6"],
        "Third John verses two through four": ["3 John 1:2-4"],
        "John verse 16": [],
        "Psalm one nineteen verse eleven": ["Psalm 119:11"],
        "Psalm one nineteen": ["Psalm 119"],
        "Psalm one twenty one": ["Psalm 121"],
        "Psalm one oh three": ["Psalm 103"],
        "Psalm one verse three": ["Psalm 1:3"],
        "Psalm one three": ["Psalm 1:3"],
        "John chapter 3 and verse 16": ["John 3:16"],
        "John chapter 3 beginning at verse 16": ["John 3:16"],
        "John 3 starting in verse 16": ["John 3:16"],
        "John chapter three, verses sixteen to eighteen": ["John 3:16-18"],
        "Romans twelve one two": ["Romans 12:1-2"],
        "Proverbs three five six": ["Proverbs 3:5-6"],
        "Romans ten nine ten": ["Romans 10:9-10"],
        "James one two three four": ["James 1:2-4"],
        "Romans eight twenty eight": ["Romans 8:28"],
        "Romans eight five nine": ["Romans 8:5"],
        "John three sixteen and seventeen": ["John 3:16-17"],
        "Psalm one hundred and nineteen": ["Psalm 119"],
        "Psalm one hundred": ["Psalm 100"],
        "Psalm one nineteen verse one oh five": ["Psalm 119:105"],
        "Psalm one nineteen one oh five": ["Psalm 119:105"],
        "Psalm 119 verses one hundred and five through one twelve": ["Psalm 119:105-112"],
        "Psalm 1 21": ["Psalm 121"],
        "Psalm 1 3": ["Psalm 1:3"],
        "Psalm 1:3": ["Psalm 1:3"],
        "Psalm twenty three one": ["Psalm 23:1"],
        "Psalm one oh how I love it": ["Psalm 1"],
        "Romans chapter eight one of the greatest chapters": ["Romans 8"],
        "meet James 2 30 pm": [],
        "check mark one two": [],
        "Mark two people on the left": [],
        "Jonah was angry": [],
        "we sang one two three": [],
        "is 3 the right number": [],
        "the job 4 you": [],
    }
    for line, want in cases.items():
        got = [r["ref"] for r in B.find_spoken(line)]
        check(got == want, f'heard "{line}" -> {want} (got {got})')
    began = time.time()
    B.find_spoken("john 3" + " " * 1900 + "x")
    check(time.time() - began < 0.2, "a line of spaces is read quickly")
    found = B.find_spoken("let's read John chapter three verse sixteen together")[0]
    check(found["heard"] == "John chapter three verse sixteen", "a heard passage keeps the words it was heard as")


ZEFANIA = """<?xml version="1.0" encoding="utf-8"?>
<XMLBIBLE biblename="Test English Bible" type="x-bible">
  <INFORMATION><identifier>TEB</identifier></INFORMATION>
  <BIBLEBOOK bnumber="43" bname="John">
    <CHAPTER cnumber="3">
      <VERS vnumber="16">For God so <STYLE fs="italic">loved</STYLE> the world.</VERS>
      <VERS vnumber="17">Not to judge, but to save.</VERS>
    </CHAPTER>
  </BIBLEBOOK>
  <BIBLEBOOK bnumber="19"><CHAPTER cnumber="23"><VERS vnumber="1">The Lord is my shepherd.</VERS><VERS vnumber="2">Green pastures.</VERS></CHAPTER></BIBLEBOOK>
</XMLBIBLE>"""

OSIS_DOC = """<?xml version="1.0" encoding="UTF-8"?>
<osis xmlns="http://www.bibletechnologies.net/2003/OSIS/namespace">
  <osisText osisIDWork="OTB" osisRefWork="Bible">
    <header><work osisWork="OTB"><title>Other Test Bible</title></work></header>
    <div type="book" osisID="John"><chapter osisID="John.3">
      <title>A heading</title>
      <verse osisID="John.3.16">God loved<note>a footnote</note> the world.</verse>
      <verse sID="John.3.17" osisID="John.3.17"/>He came <w lemma="x">to save</w> it.<verse eID="John.3.17"/>
    </chapter></div>
  </osisText>
</osis>"""


def files():
    zef = B.read_bible("teb.xml", ZEFANIA.encode())
    check(zef["name"] == "Test English Bible" and zef["abbreviation"] == "TEB", "a Zefania Bible keeps its name and abbreviation")
    check(zef["books"]["John"]["3"]["16"] == "For God so loved the world.", "a Zefania verse keeps the words inside its styles")
    check(zef["books"]["Psalms"]["23"]["1"] == "The Lord is my shepherd.", "a Zefania book with only a number is found by it")
    osis = B.read_bible("otb.xml", OSIS_DOC.encode())
    check(osis["name"] == "Other Test Bible" and osis["abbreviation"] == "OTB", "an OSIS Bible keeps its title and work name")
    check(osis["books"]["John"]["3"]["16"] == "God loved the world.", "an OSIS verse leaves out footnotes")
    check(osis["books"]["John"]["3"]["17"] == "He came to save it.", "an OSIS milestone verse gathers the words between its marks")
    check("A heading" not in json.dumps(osis["books"]), "OSIS headings are not verse words")
    own = B.read_bible("mine.json", json.dumps({"name": "Mine", "abbreviation": "MN", "books": {"Jn": {"1": {"1": "In the beginning."}}}}).encode())
    check(own["books"]["John"]["1"]["1"] == "In the beginning.", "a JSON Bible's book names are read by any of their names")
    check(refused(lambda: B.read_bible("x.xml", b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><XMLBIBLE/>'), "entities"), "a Bible file that declares entities is refused")
    check(refused(lambda: B.read_bible("x.txt", b"In the beginning"), "Zefania"), "a file in no Bible format is refused, naming the formats")
    check(refused(lambda: B.read_bible("x.xml", b"<XMLBIBLE></XMLBIBLE>"), "No verses"), "a Bible with no verses is refused")
    def john(inside, before="", encoding="utf-8"):
        text = f'{before}<XMLBIBLE biblename="Z"><BIBLEBOOK bnumber="43"><CHAPTER cnumber="3">{inside}</CHAPTER></BIBLEBOOK></XMLBIBLE>'
        try:
            return B.read_bible("z.xml", text.encode(encoding))["books"]["John"]["3"]
        except B.BibleError as error:
            return str(error)
        except Exception as error:   # anything else is a crash
            return type(error).__name__

    def osis_words(inside):
        text = f'<osis xmlns="x"><osisText osisIDWork="O"><header><work osisWork="O"><title>O</title></work></header><div>{inside}</div></osisText></osis>'
        try:
            return B.read_bible("o.xml", text.encode())["books"]
        except B.BibleError as error:
            return str(error)
        except Exception as error:
            return type(error).__name__

    for what, got, want in (
            ("a footnote in a Zefania verse is not read out", john('<VERS vnumber="16">God<NOTE>Or <I>gods</I></NOTE> loved.</VERS>'), {"16": "God loved."}),
            ("a line break is a space", john('<VERS vnumber="16">God<BR art="x-nl"/>loved.</VERS>'), {"16": "God loved."}),
            ("a verse numbered 16a", john('<VERS vnumber="16a">God</VERS><VERS vnumber="16b">loved.</VERS>'), {"16": "God loved."}),
            ("a verse with no usable number is left out", john('<VERS vnumber="x">No</VERS><VERS vnumber="16">God</VERS>'), {"16": "God"}),
            ("a file in Latin-1 that says so", john('<VERS vnumber="16">f\u00fcr</VERS>', '<?xml version="1.0" encoding="ISO-8859-1"?>', "latin-1"), {"16": "f\u00fcr"}),
            ("a file in Windows letters that does not say so", john('<VERS vnumber="16">f\u00fcr</VERS>', "", "cp1252"), {"16": "f\u00fcr"}),
            ("a file in UTF-16", john('<VERS vnumber="16">f\u00fcr</VERS>', '<?xml version="1.0" encoding="UTF-16"?>', "utf-16"), {"16": "f\u00fcr"}),
            ("lines of poetry are kept apart", osis_words('<verse osisID="Ps.23.1"><l>The Lord</l><l>is my</l></verse>'), {"Psalms": {"23": {"1": "The Lord is my"}}}),
            ("a work's name before an OSIS id", osis_words('<verse osisID="KJV:John.3.16">God</verse>'), {"John": {"3": {"16": "God"}}}),
            ("an empty OSIS id is left out", osis_words('<verse osisID=" ">No</verse><verse osisID="John.3.16">God</verse>'), {"John": {"3": {"16": "God"}}}),
            ("verses a translation joins are kept together", osis_words('<verse osisID="John.3.17 John.3.18">Both.</verse>'), {"John": {"3": {"17-18": "Both."}}}),
            ("joined verses between marks", osis_words('<verse sID="a" osisID="John.3.17 John.3.18"/>Both.<verse eID="a"/>'), {"John": {"3": {"17-18": "Both."}}}),
            ("joined verses in Zefania", john('<VERS vnumber="16-17">Both.</VERS>'), {"16-17": "Both."}),
            ("table cells are kept apart", osis_words('<verse osisID="Ezra.2.3"><table><row><cell>Parosh</cell><cell>2172</cell></row></table></verse>'), {"Ezra": {"2": {"3": "Parosh 2172"}}}),
            ("headings, speakers and cross references are not verse words", osis_words('<verse osisID="John.3.16"><list><head>List</head></list><speaker>He</speaker>God<reference>Gen 1:1</reference> loved</verse>'), {"John": {"3": {"16": "God loved"}}}),
            ("a raised note number is not a verse word", john('<VERS vnumber="16">God<SUP>1</SUP> loved</VERS>'), {"16": "God loved"}),
            ("a document type that lists its parts", john('<VERS vnumber="16">God</VERS>', "<!DOCTYPE XMLBIBLE [<!ELEMENT XMLBIBLE ANY>]>"), {"16": "God"}),
            ("deep nesting is read", osis_words("<q>" * 5000 + '<verse osisID="John.3.16">God</verse>' + "</q>" * 5000), {"John": {"3": {"16": "God"}}})):
        check(got == want, f"{what}: {str(got)[:120]}")
    check("entities" in str(john('<VERS vnumber="16">&b;</VERS>', "<!--" + "x" * 6000 + '--><!DOCTYPE a [<!ENTITY b "c">]>')), "entities are refused wherever they are declared")
    for text in ('{"name": 5, "books": {"John": {"3": {"16": "G"}}}}', '{"name": "x", "abbreviation": ["a"], "books": {"John": {"3": {"16": "G", "\u00b2": "no"}}}}'):
        try:
            got = B.read_bible("mine.json", text.encode())["books"]
        except Exception as error:
            got = type(error).__name__
        check(got == {"John": {"3": {"16": "G"}}}, f"a JSON Bible with an odd name or number is still read: {got}")
    check(refused(lambda: B.read_bible("x.json", b'{"a":' * 200000), "JSON"), "JSON nested too deeply is refused")
    began = time.time()
    check(refused(lambda: B.read_bible("x.xml", b"<!DOCTYPE" * 40000), "XML"), "a file of broken document types is refused")
    john('<VERS vnumber="16">a</VERS>' * 60000)
    check(time.time() - began < 3, f"an odd file is read or refused quickly: {time.time() - began:.1f} s")
    json.dumps(B.read_bible("s.json", b'{"name": "\\ud800", "books": {"John": {"3": {"16": "G\\ud800"}}}}'), ensure_ascii=False).encode()
    joined = {"books": {"John": {"3": {"16": "a", "17-18": "b", "19": "c"}}}}
    check(B.passage(joined, B.parse_reference("John 3:18-19")) == [(17, 18, "b"), (19, 19, "c")], "asking for a joined verse brings the verses it is joined to")
    long = {"books": {"Psalms": {"119": {str(n): "w" for n in range(1, 177)}}}}
    check(len(B.passage(long, B.parse_reference("Psalm 119"))) == 176, "a long chapter is not cut short")
    words = B.passage(zef, B.parse_reference("John 3:16-17"))
    check([n for n, _, _ in words] == [16, 17], "a passage is its verses in order")
    check([n for n, _, _ in B.passage(zef, B.parse_reference("Psalm 23"))] == [1, 2], "a whole chapter is every verse in it")
    check(B.passage(zef, B.parse_reference("Romans 8:28")) == [], "a passage the translation does not have is empty")


def main():
    written()
    spoken()
    files()
    print(f"\n{len(failures)} failed" if failures else "\nAll Bible checks passed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
