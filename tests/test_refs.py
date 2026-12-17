import pytest
from pytest import fail
from usfmtc import readFile
from usfmtc.usfmgenerate import usx2usfm
from usfmtc.usxcursor import USXCursor, MissingRefError
from usfmtc.reference import Ref, RefList, RefRange, BookNamesEnvironment
import os, io
import xml.etree.ElementTree as et

# To see the print() output of passing tests, run pytest -s

def check_ref(ref, product=None, book=None, chapter=None, verse=None, subverse=None,
                   word=None, char=None, mrkrs=None):
    r = Ref(product=product, book=book, chapter=chapter, verse=verse, subverse=subverse,
                    word=word, char=char, mrkrs=mrkrs)
    return r == ref

def asusfm(root):
    with io.StringIO() as fh:
        usx2usfm(fh, root)
        res = fh.getvalue()
    return res

jon_usfm = readFile(os.path.join(os.path.dirname(__file__), "32JONBSB.usfm"))
bkenv = BookNamesEnvironment(os.path.join(os.path.dirname(__file__), "BookNames.xml"))

def _get_textref(s):
    r = Ref(s)
    res = jon_usfm.gettext(r)
    return r, res

def _r(bk, chap, verse, subv=None):
    return Ref(book=bk, chapter=chap, verse=verse, subverse=subv)

def _t(s, *r):
    res = RefList(s)
    if len(res) != len(r):
        fail("Failed '{}' resulted in {} references, {}, rather than {}".format(s, len(res), res, len(r)))
    for z in zip(res, r):
        if z[0] != z[1]:
            fail("Reference list failed '{}', {} != {}".format(s, z[0], z[1]))
    if str(res) != s:
        fail("{} != canonical string of {}".format(s, str(res)))
    print("{} = {}".format(s, str(res)))

def _listtest(s, a):
    res = RefList(s)
    res.simplify()
    base = RefList(a)
    if res != base:
        fail("{} simplified to {} instead of {}".format(s, res, base))
    print("{} -> {}".format(s, res))

def _o(a, b, res):
    x = RefList(a)[0]
    y = RefList(b)[0]
    if (isinstance(res,tuple)):
      restup=res
      restupd=f"x<y {restup[0]}, y<x {restup[1]}, x in y {restup[2]}"
    else:
      restup=(res,res,res)
      restupd=res
    a = (y<x)
    b = (x<y)
    #print(f"y<x :{a} x<y:{b}")
    if restup[0] != b:
        raise fail(f"{x} should be < {y} [expect: {restupd}]")
    if restup[1] != a:
        raise fail(f"{y} should not be < {x} [expect: {restupd}]")
    if (x in y) != restup[2]:
        raise fail(f"{x} in {y} should be {res}")
    print("{} <-> {} ({})".format(x, y,restupd))

def _do_findreftest(ref):
    res = jon_usfm.getrefs(ref, titles=False).xml
    et.dump(res)
    print(asusfm(res))
    if len(res) != 8 or len(res[3]) != 1 or "vomited" not in res[-1][-1].tail:
        fail(f"{len(res)=}, {res[-1][-1].tail=}")

def _type_test(srange, ref, text):
    tdoc = jon_usfm.getrefs(srange, titles=False)
    loc = USXCursor(ref, tdoc)
    tdoc.insert_text(loc, text)
    return tdoc

#### The tests

def test_basic():
    r = Ref("JHN 3:16")
    rr = Ref("12", context=r)

    if not check_ref(r, None, "JHN", 3, 16):
        fail(f"{r} is not JHN 3:16")
    if not check_ref(rr, None, "JHN", 3, 12):
        fail(f"{rr} is not JHN 3:12")

def test_range():
    r = RefList("JHN 3:16-18")

    if not check_ref(r[0].first, None, "JHN", 3, 16):
        fail(f"{r[0].first} is not JHN 3:16")
    if not check_ref(r[0].last, None, "JHN", 3, 18):
        fail(f"{r[0].last} is not JHN 3:18")

def test_findreftext():
    r = Ref("JON 3:6!3")
    loc = USXCursor.fromRef(r, jon_usfm)

    if loc.el.tag != "verse" and loc.attrib != " tail" and loc.char != 18:
        fail(f"{r} resulted in {loc}")
    end = Ref("JON 3:6!4")
    eloc = USXCursor.fromRef(end, jon_usfm, atend=True)
    if eloc.el.tag != "verse" and eloc.attrib != " tail" and eloc.char !=24:
        fail(f"{end} resulted in {eloc}")
    res = eloc.el.tail[loc.char:eloc.char]
    if res != "reached the":
        fail(f"{res} != 'reached the'")

def test_findref2():
    ref = Ref("JON 2:8-end")
    _do_findreftest(ref)

def test_getrefs():
    refs = list(RefList("JON 1:3; 2:4-5; 3:9-end"))
    res = jon_usfm.getrefs(*refs)
    root = res.getroot()
    print(res.outUsfm())
    print(res.outUsx())
    if len(root) != 17 or root[5].get("vid", "") != "JON 1:3":
        fail(f"{len(root)=}")

@pytest.mark.parametrize("ref, verses", [
    ("JON 1:20", []),                       # chapter 1 has 17 verses
    ("JON 1:20-2:2", ["1", "2"]),           # starts at the next verse there is (2:1)
    ("JON 1:16-20", ["16", "17"]),          # ends at the last verse there is
    ("JON 2:12-13", []),
    ("JON 5:1", []),
])
def test_getrefs_missing(ref, verses):
    """ With missing="ignore", a ref starts at the next verse in the book and ends
        at the last one in it, and gives nothing if none of it is there """
    res = jon_usfm.getrefs(*RefList(ref), missing="ignore")
    assert [v.get("number") for v in res.getroot().iter("verse")] == verses

def test_getrefs_missing_error():
    with pytest.raises(MissingRefError):
        jon_usfm.getrefs(*RefList("JON 1:20"))

def test_textref1():
    r = Ref("JON 2:8!2-4")
    res = jon_usfm.gettext(r)
    print(res)
    if res != "who cling to":
        fail(f"Text not found. Got '{res}'")

def test_gen1():
    _t("GEN 1:1", _r("GEN", 1, 1))

def test_jhn3():
    _t("JHN 3", _r("JHN", 3, None))

def test_3jn():
    _t("3JN 3", _r("3JN", 1, 3))

def test_1co():
    _t("1CO 6:5a", _r("1CO", 6, 5, "a"))

def test_range1co():
    _t("1CO 6:5a-10", RefRange(_r("1CO", 6, 5, "a"), _r("1CO", 6, 10)))

def test_mat5():
    _t("MAT 5:1-7", RefRange(_r("MAT", 5, 1), _r("MAT", 5, 7)))

def test_mat7():
    _t("MAT 7:1,2; 8:6b-9:4", _r("MAT", 7, 1), _r("MAT", 7, 2), RefRange(_r("MAT", 8, 6, "b"), _r("MAT", 9, 4)))

def test_luk3():
    _t("LUK 3:35-end", RefRange(_r("LUK", 3, 35), _r("LUK", 3, -1)))

def test_rom1():
    _listtest("ROM 1; MAT 3:4-11; ROM 1:3-2:7", "MAT 3:4-11; ROM 1-2:7")

def test_gen1_1():
    _t("GEN 1:1-3; 3:2-11; LUK 4:5", RefRange(_r("GEN", 1, 1), _r("GEN", 1, 3)), RefRange(_r("GEN", 3, 2), _r("GEN", 3, 11)), _r("LUK", 4, 5))

def test_jud():
    _t("JUD 1,2,4", _r("JUD", 1, 1), _r("JUD", 1, 2), _r("JUD", 1, 4))

def test_gen1_1a():
    _o("GEN 1:1", "EXO 2:3", (True,False,False))

def test_exo2():
    _o("EXO 2:4", "EXO 2", (False,False,True))

def test_exo2a():
    _o("EXO 2:4-5", "EXO 2", (False,False,True))

def test_exo2b():
    _o("EXO 2:4-5", "EXO 3", (True,False,False))

def text_exo2c():
    _o("EXO 2:1-2", "EXO 2:1-5", (False,False,True))

def test_exo2d():
    _o("EXO 2:1-2", "EXO 2:2-7", (False,False,False))

def test_exo2e():
    _o("EXO 2:1-2", "EXO 2:3-6", (True,False,False))

def test_gen2():
    _o("GEN 2:1-2", "EXO 2:3-6", (True,False,False))

def test_deu2():
    _o("DEU 2:1-2", "EXO 2:3-6", (False,True,False))

def test_exo2f():
    _o("EXO 2:2-3", "EXO 2:1-5", (False,False,True))

def test_exo27():
    _t("EXO 27:5; 38:1-6", _r("EXO", 27, 5), RefRange(_r("EXO", 38, 1), _r("EXO", 38, 6)))

# ChatGPT tests:
def test_invalid_ref():
    try:
        r = Ref("INVALID 1:1")
        fail("Invalid reference did not raise an error")
    except SyntaxError:
        pass

def test_cross_book_range():
    r = RefList("JON 3:10 - MIC 1:2", bookranges=True)
    if not check_ref(r[0].first, None, "JON", 3, 10):
        fail(f"{r.first} is not JON 3:10")
    if not check_ref(r[-1].last, None, "MIC", 1, 2):
        fail(f"{r.last} is not MIC 1:2")

def test_partial_chapter():
    r = Ref("JON 2")
    if not check_ref(r.first, None, "JON", 2, None):
        fail(f"{r.first} is not JON 2")

def test_textref_boundary():
    r, res = _get_textref("JON 3:10!1-2")
    print(res)
    if res != "When God":
        fail(f"{r}: Unexpected result: {res}")

def test_multiple_ranges():
    refs = RefList("JON 1:1-3; 2:4; 3:8-end")
    res = jon_usfm.getrefs(*refs, titles=False)
    root = res.getroot()
    et.dump(root)

    if len(root) != 13:
        fail(f"Incorrect range extraction: {len(root)=}")

def test_chapter_only_range():
    r = Ref("JON 3").expand()
    if not check_ref(r.first, None, "JON", 3, 1):
        fail(f"{r.first} is not JON 3:1")

def test_single_verse():
    r = Ref("JON 1:1")
    if not check_ref(r.first, None, "JON", 1, 1):
        fail(f"{r.first} is not JON 1:1")

def test_multi_book_list():
    refs = RefList("JON 1:1; MIC 2:3; NAH 1:7")
    if len(refs) != 3:
        fail("Expected three references")

def test_edge_case_verse():
    r = Ref("JON 4:11")
    if not check_ref(r.first, None, "JON", 4, 11):
        fail(f"{r.first} is not JON 4:11")

def test_reverse_range():
    try:
        r = RefList("JON 3:5 - JON 2:1")
        fail("Reverse range did not raise an error")
    except ValueError:
        pass

def test_reference_with_suffix():
    r = Ref("JON 3:10a")
    if not check_ref(r.first, None, "JON", 3, 10):
        fail(f"{r.first} is not JON 3:10a")
    if not check_ref(r.first, None, "JON", 3, 10, "a"):
        fail(f"{r.first} is not JON 3:10")

def test_overlapping_ranges():
    refs = RefList("JON 1:3-5; 1:4-6")
    if len(refs) != 2:
        fail("Expected two overlapping references")

def test_whitespace_in_ref():
    try:
        r = Ref("  JON   2 :  3 ")
        fail(f"{r.first} has whitespace in it and should fail")
    except SyntaxError:
        pass

def test_missing_chapter():
    try:
        r = Ref("JON :5")
        fail("Missing chapter did not raise an error")
    except SyntaxError:
        pass

def test_long_reference():
    r = RefList("JON 1:1-4:11")
    if not (check_ref(r[0].first, None, "JON", 1, 1) and check_ref(r[0].last, None, "JON", 4, 11)):
        fail("Long reference not parsed correctly")

@pytest.mark.skip
def test_empty_reference():
    try:
        r = Ref("")
        fail("Empty reference did not raise an error")
    except SyntaxError:
        pass

def test_invalid_book_code():
    r = Ref("XYZ 1:1")
    if r.isvalid():
        fail("Invalid book code did not raise an error")

def test_multiple_chapters():
    refs = RefList("JON 2:1-3:5")
    if not (check_ref(refs[0].first, None, "JON", 2, 1) and check_ref(refs[0].last, None, "JON", 3, 5)):
        fail("Multiple chapters not handled correctly")

def test_partial_verse():
    r = Ref("JON 3:10!1-4")
    res = jon_usfm.gettext(r)
    if "God" not in res:
        fail(f"Partial verse not extracted correctly. Got '{res}'")

def test_ref_with_extra_text():
    try:
        r = Ref("JON 3:10abc")
        fail(f"Reference {r} with extra text did not raise an error")
    except SyntaxError:
        pass

@pytest.mark.skip
def test_range_with_negative_chapter():
    try:
        r = Ref("JON -1:5")
        fail(f"Negative chapter did not raise an error. Got {r}")
    except SyntaxError:
        pass

@pytest.mark.skip
def test_incomplete_reference():
    try:
        r = Ref("JON")
        fail("Incomplete reference did not raise an error")
    except SyntaxError:
        pass

def test_large_chapter_number():
    r = Ref("JON 999:1")
    if r.isvalid():
        fail("Large chapter number did not raise an error")

### Markers

def test_parsemarker():
    r, res = _get_textref("JON 1:4!s1!2")
    if res != "Great":
        fail(f"{r}: {res}")

def test_footnote1():
    r, res = _get_textref("JON 1:13!f!5")
    if res != "dug":
        fail(f"{r}: {res}")

# @pytest.mark.skip
def test_footnote2():
    r, res = _get_textref("JON 1:13!5!f!5")
    if res != "dug":
        fail(f"{r}: {res}")

def test_verselist():
    r = Ref("JHN 3:16,17,18")
    if str(r.last) != "JHN 3:18":
        fail(f"{r}")

def test_badverselist():
    try:
        r = Ref("JHN 3:16,18")
        fail("Non contigous list returned {r}")
    except SyntaxError:
        pass

def test_goodreflistattr():
    r = RefList("JHN 3:16, 19, 30", strict=False)
    if r.chapter != 3:
        fail("The chapter of {r} is not 3")

def test_badreflistattr():
    r = RefList()
    try:
        x = r.chapter
        fail("Empty RefList has chapter {x}")
    except AttributeError:
        pass

def test_unequalrangeattr():
    r = Ref("JHN 3:16-4:3", strict=True)
    try:
        x = r.chapter
        fail(f"Unequal chapters in RefRange returned {x}")
    except AttributeError:
        pass

def test_reflistspace():
    r = RefList("MRK PHP 1JN 2JN 3JN JUD", sep=" ")
    print(r)
    if len(r) != 6:
        fail(f"{r} should have 6 books in it")

def test_reflistcomma():
    r = RefList("GEN 1-10 LUK, 2JN REV 3-13", sep=" ")
    print(r)
    if len(r) != 4:
        fail(f"{r} should have 4 books in it")

def test_refbidi():
    r = Ref("GEN 1:22\u200F-23")
    if r.sep != "\u200F-" or "\u200F" not in str(r):
        fail(f"{r} should contain bidi control")

def test_lt():
    r = Ref("ACT")
    o = Ref("ACT 1:1")
    if r < o or o < r:
        fail(f"{r} and {o} cannot be less than each other")

def test_reflistref():
    r = Ref("GEN 1:1-20,13,19")
    print(r)
    if r.last != Ref("GEN 1:20"):
        fail(f"{r} is not GEN 1:1-20")

def test_reflistsimplify():
    r = RefList("JHN 3:16 GEN 1:1, PSA 23 ISA 53 PSA 23:1")
    r.simplify()
    print(r)
    if len(r) != 4 or r[1].first.verse is not None or r[1].first != r[1].last:
        fail(f"{r} is not simple")

def test_isvalid():
    r = Ref("PSA 23:10")
    if r.isvalid():
        fail(f"{r} should not be valid")

def test_bidi():
    r = Ref("GEN 1\u200F:23 \u200F- 24")
    print(r)
    if not r.isvalid():
        fail(f"{r} should be valid")

def test_subdoc1():
    res = jon_usfm.getrefs(*RefList("JON 1:4-8; 4:9-11"), headers=True, titles=False)
    et.dump(res.getroot())
    f = res.outUsfm(None, forcevid=True)
    print(f)
    if "Acts 27:13-26" not in f and "vid|JON 4:9" not in f:
        fail(f"{f} does not contain section heads or the right vid markers")
    if f.count('vid') != 2:
        fail(f"{f} wrong number of \\vid in the text")

def test_subdoc2():
    res = jon_usfm.getrefs(*RefList("JON 1:1-3"), titles=False)
    et.dump(res.getroot())
    f = res.outUsfm(None, forcevid=True)
    print(f)
    if len(res.getroot()) != 6:
        fail(f"{f} has {len(res.getroot())} children and not 6")

def test_finalv():
    res = jon_usfm.getrefs(Ref("JON 1:17"), titles=False)
    et.dump(res.xml)
    f = res.outUsfm(None, forcevid=True)
    print(f)
    if "\\c" in f:
        fail(f"{f} contains more than text")

def test_booklist1():
    r = RefList("GEN EXO LEV NUM PSA")
    r.simplify()
    if len(r) != 5:
        fail(f"{r} doesn't have 5 books")
    r.simplify(bookranges=True)
    if len(r) != 2:
        fail(f"{r} should have 2 elements")

def test_rangebooks():
    r = RefList("2JN 1-3JN 14")
    r.simplify()
    if len(r) != 2:
        fail(f"{r} should have 2 elements")

def test_rangeseq():
    r = RefList("DEU 16:1, 19:1, 2, 3, 4")
    r.simplify()
    print(r.str())
    if "19-2" in str(r):
        fail(f"{r} has {len(r)} refs: {r[0]}, {r[1]}")

def test_subsetemptyfinal():
    usfm = r"""\id ISA test
\c 4
\q1 \v 4 Ka wakava some other text
\q2 This is a secondary line
\q1 Now another line of poetry:
\q2 with its secondary.
\q1 More lines of poetry:
\q2 with its secondary again.
\b
\q1
\v 5 The start of another verse
\q2 And the secondary line for this verse
\s A subheading leading forward
\q1
\v 6 Another verse
\q2 with its secondary
"""
    doc = readFile(usfm, informat="usfm")
    doc.canonicalise()
    subdoc = doc.getrefs(Ref("ISA 4:4-5"))
    f = subdoc.outUsfm(None)
    if '\\s' in f:
        fail(f"{f} has a final section")

def test_localbook():
    ref = Ref("GEN 3:2")
    bk = bkenv.localbook(ref.book, level=1)
    if bk != "Genesis":
        fail(f"{bk} from {ref} is not Genesis")

@pytest.mark.parametrize("s, bk", [("Judge", "JDG"), ("Judges", "JDG"), ("jdg", "JDG"),
        ("Jud", "JUD"), ("Song", "SNG"), ("Psalm", "PSA"), ("Est", "EST"), ("Dan", "DAN"),
        ("Judges B", "JDB"), ("Judith", "JDT")])
def test_parsebook(s, bk):
    res = bkenv.parsebook(s)
    if res != bk:
        fail(f"{s} parsed as {res} instead of {bk}")

@pytest.mark.parametrize("s, res", [
    ("1 John 1:1-4", "1JN 1:1-4"),
    ("1 John", "1JN"),
    ("The First Letter of John 2:3", "1JN 2:3"),
    ("Song of Songs 2:1", "SNG 2:1"),
    ("1 Corinthians 13:4-7; 2 Cor 1", "1CO 13:4-7; 2CO 1"),
    ("Judges B 3:4", "JDB 3:4"),
    ("Judges 3:4", "JDG 3:4"),
    ("Jn 3:16-18; Rom 1", "JHN 3:16-18; ROM 1"),
    ("1Jn 1:1", "1JN 1:1"),
])
def test_parse_localbook(s, res):
    """ Local book names, which may contain spaces, parse in a BookNames environment """
    if (r := RefList(s, env=bkenv).str()) != res:
        fail(f"{s} parsed as {r} instead of {res}")

@pytest.mark.parametrize("s, product", [("BSB:JHN 3:16", "BSB"), ("a+b:JHN 3:16-18", "a+b"), ("JHN 3:16", None)])
def test_product(s, product):
    """ A product (translation) id prefix parses and writes back as it was """
    r = RefList(s)
    if r[0].first.product != product or r.str() != s:
        fail(f"{s} has product {r[0].first.product!r} and writes as {r.str()}")

@pytest.mark.parametrize("s, res, products", [
    ("BSB:JHN 3:16-18; ROM 1", "BSB:JHN 3:16-18; ROM 1", ["BSB", "BSB"]),
    ("en+BSB.JHN 3:16; +.ROM 1", "en+BSB:JHN 3:16; +:ROM 1", ["en+BSB", ""]),
    ("BSB:JHN 3:16; WEB:ROM 1; ACT 2", "BSB:JHN 3:16; WEB:ROM 1; ACT 2", ["BSB", "WEB", "WEB"]),
    ("BSB:JHN 21:24-ACT 1:2", "BSB:JHN 21:24-end; ACT 1:1-2", ["BSB", "BSB"]),
    ("BSB:3JN 1:14-JUD 1:2", "BSB:3JN 14-end; JUD 1-2", ["BSB", "BSB"]),
])
def test_product_context(s, res, products):
    """ A product carries over to later references, as context, including when
        a range is split into books """
    r = RefList(s)
    if r.str() != res or [x.first.product for x in r] != products:
        fail(f"{s} gave {r.str()} with products {[x.first.product for x in r]}")

@pytest.mark.parametrize("s, res, products", [
    ("JON 1:1; en+BSB:JON 1:2; +:JON 1:3; 1:4", "JON 1:1,en+BSB:JON 1:2,+:JON 1:3,4", [None, "en+BSB", "", None]),
    ("+:JON 1:3", "JON 1:3", [""]),
    ("BSB:JHN 3:16; +:ROM 1; GEN 1", "BSB:JHN 3:16; +:ROM 1; GEN 1", ["BSB", "", None]),
])
def test_product_reset(s, res, products):
    """ A +: goes back to no product """
    r = RefList(s)
    if r.str() != res or [x.first.product for x in r] != products:
        fail(f"{s} gave {r.str()} with products {[x.first.product for x in r]}")
    if RefList(r.str()).str() != res:
        fail(f"{res} doesn't round trip")

@pytest.mark.parametrize("s, res", [
    ("JON 1:14-16", ["JON 1:14", "JON 1:15", "JON 1:16"]),
    # an end past the end of its chapter, in the default (org) versification
    ("JON 1:15-17", ["JON 1:15", "JON 1:16"]),
    ("JON 4:10-12", ["JON 4:10", "JON 4:11"]),
    ("JON 4:11-MIC 1:1", ["JON 4:11", "MIC 1:1"]),
])
def test_allrefs_end(s, res):
    """ Iterating a range stops at its end """
    r = [x.str() for x in RefList(s).allrefs()]
    if r != res:
        fail(f"{s} gave {r}")

def test_product_all():
    r = RefList("BSB:JHN 21:24-ACT 1:2")
    for fn in ("allbooks", "allchaps", "allrefs"):
        if any(x.first.product != "BSB" for x in getattr(r, fn)()):
            fail(f"{fn} lost the product: {[str(x) for x in getattr(r, fn)()]}")

def test_parsebook_single():
    if "j" in bkenv.bookstrings:
        fail(f"Single letter j maps to {bkenv.bookstrings['j']}")

def test_subsetrange():
    usfm = r'''\id JHN test
\c 4
\p
\v 1-3 This is a verse range and we will ask for a subrange within it.
\v 4 We should bound our range.
'''
    doc = readFile(usfm, informat="usfm")
    doc.canonicalise
    subdoc = doc.getrefs(Ref("JHN 4:1-2"))
    f = subdoc.outUsfm(None)
    print(f)
    if 'verse' not in f:
        fail(f"{f} is not the right range")

def test_bookrange():
    '''Not a required part of the spect, but nice to have'''
    ref = RefList("GEN-REV", bookranges=True)
    ref.simplify(bookranges=True)
    if not any(x.first.book == "MAT" for x in ref):
        fail(f"GEV-REV -> {ref} is missing MAT")

def test_booklist():
    t = "GEN EXO 2-3 ECC EST"
    ref = RefList(t, bookranges=True)
    ref.simplify(bookranges=True, sort=False)
    print(f"{t} -> {ref}")
    if any(x.first.book == "ISA" for x in ref):
        fail(f"{t} -> {ref}")

def test_onechap():
    t = "3JN 4"
    ref = Ref(t)
    print(f"{t}->{ref} and {ref.str(fullchap=True)}")
    if "1" in str(ref):
        fail(f"{t} -> {ref} but should not show chapter")
    if "1" not in ref.str(fullchap=True):
        fail(f"{t} -> {ref.str(fullchap=True)} should show chapter")

def test_booklt():
    r = Ref("PHM 1")
    s = Ref("PHM")
    if s < r:
        fail(f"{s} < {r}")
    elif r < s:
        fail(f"{r} < {s}")
        
def test_subset1():
    s = r'''\id PSA subset1
\vid|PSA 89:52\*
\q1 \v 52 Blessed is the \nd Lord\nd* forever! \q2 Amen and amen! \ms1 BOOK IV (Psalms 90–106) \c 90 \d A prayer by Moses, the godly man \s1 Life is Short \q1 \v 1 Lord, you’ve been our refuge \q2 from generation to generation. \q1 \v 2 Before the mountains were formed \q2 or the earth and the world were brought forth, \q3 you are God from eternity to eternity.'''
    doc = readFile(s, informat="usfm")
    doc.canonicalise()
    subdoc = doc.getrefs(Ref("PSA 90:1"))
    f = subdoc.outUsfm(None)
    if r'\ms1' not in f:
        fail(f"ms1 missing from {f}")

def test_subset2():
    s = r'''\id PSA subset2
\vid|PSA 106:48\*
\q1 \v 48 Blessed are you, \nd Lord\nd* God of Israel, \q2 from eternity to eternity; \q1 Let all the people say, “Amen!” \q2 Hallelujah! \ms1 BOOK V (Psalms 107–150) \c 107 \s1 Gratitude for God’s Deliverance \q1 \v 1 Give thanks to the \nd Lord\nd*, for he is good! \q2 His gracious love exists forever. \q1 \v 2 Let those who have been redeemed by the \nd Lord\nd* declare it— \q2 those whom he redeemed \q3 from the power of the enemy,'''
    doc = readFile(s, informat="usfm")
    doc.canonicalise()
    subdoc = doc.getrefs(Ref("PSA 107:1"))
    f = subdoc.outUsfm(None)
    if r'\ms1' not in f:
        fail(f"ms1 missing from {f}")

def test_chapd():
    s = r'''\id PSA LEB
\c 78
\cl Psalm 78
\s1 God’s Faithfulness in Israel’s History
\d A maskil of Asaph.\f + \fr Ps 78 \ft The Hebrew Bible counts the superscription as the first verse of the psalm \f*
\q1 
\v 1 Listen, O my people, to my teaching.
\q1 Incline your ears to the words of my mouth.
'''
    doc = readFile(s, informat="usfm")
    doc.canonicalise()
    t = doc.gettext(Ref("PSA 78!d!2"))
    if t != "maskil":
        fail(f"Expected 'maskil' got {t} in {s}")

def test_chap0():
    s = r'''\id PSA LEB
\c 78
\cl Psalm 78
\s1 God’s Faithfulness in Israel’s History
\d A maskil of Asaph.\f + \fr Ps 78 \ft The Hebrew Bible counts the superscription as the first verse of the psalm \f*
\q1 
\v 1 Listen, O my people, to my teaching.
\q1 Incline your ears to the words of my mouth.
'''
    doc = readFile(s, informat="usfm")
    doc.canonicalise()
    t = doc.gettext(Ref("PSA 78:0!d!2"))
    if t != "maskil":
        fail(f"Expected 'maskil' got {t} in {s}")

def test_chap0f():
    s = r'''\id PSA LEB
\c 78
\cl Psalm 78
\s1 God’s Faithfulness in Israel’s History
\d A maskil of Asaph.\f + \fr Ps 78 \ft The Hebrew Bible counts the superscription as the first verse of the psalm \f*
\q1 
\v 1 Listen, O my people, to my teaching.
\q1 Incline your ears to the words of my mouth.
'''
    doc = readFile(s, informat="usfm")
    doc.canonicalise()
    t = doc.gettext(Ref("PSA 78!d!f!2"))
    if t != "78":
        fail(f"Expected '78' got {t} in {s}")

    

@pytest.mark.parametrize("s, fn, res", [
    ("GEN", "end", ["GEN 50:26"]),
    ("GEN-LEV", "allbooks", ["GEN", "EXO", "LEV"]),
    ("JHN 21:24-ACT 1:2", "allbooks", ["JHN 21:24-25", "ACT 1:1-2"]),
    ("JHN 1-2", "allchaps", ["JHN 1", "JHN 2"]),
    ("GEN-EXO", "allchaps", [f"GEN {i}" for i in range(1, 51)] + [f"EXO {i}" for i in range(1, 41)]),
    ("JHN 1:50-2:3", "allchaps", ["JHN 1:50-51", "JHN 2:1-3"]),
    ("JHN 1-2", "allrefs", [f"JHN 1:{i}" for i in range(1, 52)] + [f"JHN 2:{i}" for i in range(1, 26)]),
    ("JHN 21:24-ACT 1:2", "allrefs", ["JHN 21:24", "JHN 21:25", "ACT 1:1", "ACT 1:2"]),
    ("MAT 5:3a-5", "allrefs", ["MAT 5:3a", "MAT 5:4", "MAT 5:5"]),
])
def test_reflist_all(s, fn, res):
    if fn == "end":
        out = [str(Ref(s).end())]
    else:
        out = [str(r) for r in getattr(RefList(s), fn)()]
    if out != res:
        fail(f"{fn} of {s} gave {out} instead of {res}")

@pytest.mark.parametrize("s, res", [
    # a note mid verse is left out, but not the text after it
    ("JON 1:13", "Nevertheless, the men rowed hard to get back to dry land, but they could not, "
                 "for the sea was raging against them more and more."),
    # paragraphs are separated by a space
    ("JON 1:16-17", "Then the men feared the LORD greatly, and they offered a sacrifice to the LORD "
                    "and made vows to Him. Now the LORD had appointed a great fish to swallow Jonah, "
                    "and Jonah spent three days and three nights in the belly of the fish."),
    # a heading inside the range is left out
    ("JON 1:17-2:1", "Now the LORD had appointed a great fish to swallow Jonah, and Jonah spent three "
                     "days and three nights in the belly of the fish. From inside the fish, Jonah "
                     "prayed to the LORD his God,"),
    # poetry, ending where the next verse starts a line
    ("JON 2:7", "As my life was fading away, I remembered the LORD. My prayer went up to You, "
                "to Your holy temple."),
    ("JON 2:8", "Those who cling to worthless idols forsake His loving devotion."),
    ("JON 1:3; 1:5!1-2", "Jonah, however, got up to flee to Tarshish, away from the presence of the LORD. "
                         "He went down to Joppa and found a ship bound for Tarshish. So he paid the fare "
                         "and went aboard to sail for Tarshish, away from the presence of the LORD.\nThe sailors"),
])
def test_gettext(s, res):
    t = jon_usfm.gettext(*RefList(s))
    if t != res:
        fail(f"{s}: got {t!r}")

def test_gettext_badverse():
    with pytest.raises(ValueError, match="out of range"):
        jon_usfm.gettext(Ref("JON 1:99"))

@pytest.mark.parametrize("s, mrkrs", [
    ("MRK 1:14!p[2]", [("p", 2, None)]),
    ("MRK 1:14!p[12]!32", [("p", 12, 32)]),
    ("MRK 1:14!s[2]!f", [("s", 2, None), ("f", None, None)]),
])
def test_mrkr_index(s, mrkrs):
    """ The ] is not part of a marker's index """
    r = Ref(s)
    res = [(m.mrkr, m.index, m.word) for m in r.mrkrs]
    if res != mrkrs:
        fail(f"{s} has markers {res}")
    if r.str(force=2) != s:
        fail(f"{s} writes as {r.str(force=2)}")


# A book code is \d\D. or \D.., so a verse with a part after a separator is not a book
@pytest.mark.parametrize("s, parts", [
    ("PSA 98:2-3a", [((98, 2, None), (98, 3, "a"))]),
    ("PSA 98:1,3a", [(98, 1, None), (98, 3, "a")]),
    ("PSA 98:3a,3b-4", [(98, 3, "a"), ((98, 3, "b"), (98, 4, None))]),
    ("PSA 98:1,2-3a,3b-4,5-6", [(98, 1, None), ((98, 2, None), (98, 3, "a")),
                                ((98, 3, "b"), (98, 4, None)), ((98, 5, None), (98, 6, None))]),
])
def test_subverse_continuations(s, parts):
    def cvs(r):
        return (r.chapter, r.verse, r.subverse)
    rl = RefList(s)
    assert [((cvs(r.first), cvs(r.last)) if isinstance(r, RefRange) else cvs(r)) for r in rl] == parts
    assert all(r.first.book == "PSA" for r in rl)
    assert str(rl) == s

@pytest.mark.parametrize("s", ["PSA 1; 1JN", "JHN 3:16-18; 1JN 2", "1KI 2:3; 2KI 4"])
def test_digit_books_after_separator(s):
    assert str(RefList(s)) == s

@pytest.mark.parametrize("bk", ["23A", "3A", "12B"])
def test_bad_book_codes(bk):
    with pytest.raises(SyntaxError):
        Ref(f"{bk} 1:1")

@pytest.mark.parametrize("s, res", [("  GEN 1:1; EXO 2", "GEN 1:1; EXO 2"), (" GEN 1:1-3", "GEN 1:1-3"),
                                    ("\tGEN 1:1;  2:3", "GEN 1:1; 2:3")])
def test_leading_space(s, res):
    assert str(RefList(s)) == res

def test_copy():
    r = Ref("GEN 1:1!p[2]")
    c = r.copy()
    assert c.identical(r) and c is not r and type(c) is type(r)
    assert c.mrkrs is not r.mrkrs and c.mrkrs == r.mrkrs
    assert str(r.copy(verse=3)) == "GEN 1:3!p[2]"
