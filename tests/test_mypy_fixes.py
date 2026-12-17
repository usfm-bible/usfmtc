# Regression tests for the runtime bugs that mypy --strict turned up. Each test failed before its fix.

import json
import pytest
from usfmtc.reference import Ref, RefList, RefJSONEncoder, _MarkerRef


# --- reference.py

def test_markerref_eq_other():
    # __eq__ read .mrkr off whatever it was given
    assert _MarkerRef("p", 2) != "p"
    assert _MarkerRef("p", 2) == _MarkerRef("p", 2)

def test_refjsonencoder_unknown():
    # super()(obj) raised "'super' object is not callable", not json's own error
    with pytest.raises(TypeError, match="not JSON serializable"):
        json.dumps(object(), cls=RefJSONEncoder)

@pytest.mark.parametrize("s, res", [("GEN", True), ("GEN 3", True), ("GEN 51", False),
                                    ("XYZ", False), ("JUD 1:25", True), ("JUD 1:26", False)])
def test_isvalid_partial(s, res):
    # a reference without a chapter or verse compared None with an int
    assert Ref(s).isvalid() == res

def test_bcv():
    # bcv numbered books from 0 and fromBCV from 1, so GEN 2:3 came back as LAO 3
    assert Ref("GEN 2:3").bcv() == 1002003
    assert Ref("MAT 2:3").bcv() == 40002003
    assert str(Ref.fromBCV(Ref("REV 22:21").bcv())) == "REV 22:21"
    with pytest.raises(ValueError):
        Ref("GEN 2").bcv()

@pytest.mark.parametrize("s, res", [("BAK 3:200", "OTH 1:1"), ("XXG 3:200", "BAK 1:1"),
                                    ("MAL 4:6", "MAT 1:1")])
def test_nextverse_nextbook(s, res):
    # a books index was used as an allbooks index, which differ after FRT, so BAK went to BAK
    assert str(Ref(s).nextverse()) == res

@pytest.mark.parametrize("s", ["GEN 1:1!p[2]", "GEN 1:1!p[2]!3", "GEN 1:1!f!2"])
def test_str_markers(s):
    # markers were left out when there was no context to compare them with
    assert str(RefList(s)) == s

@pytest.mark.parametrize("s, res", [("GEN 1:1-EXO 2:3", "GEN; EXO 1:1-2:3"),
                                    ("GEN 1-EXO 2", "GEN; EXO 1:1-2"),
                                    ("+X:GEN 1-EXO 2", "X:GEN; EXO 1:1-2")])
def test_bookrange_wholebook(s, res):
    # verse was compared with "1", and a range from chapter 1 gave only that chapter
    r = RefList(s, bookranges=True)
    assert str(RefList(r.bookrange(r[0]))) == res


# --- usfm.py, usxmodel.py

from usfmtc import readFile
from usfmtc.usxmodel import addorncv, getlinkages
from usfmtc.xmlutils import ParentElement

def test_addindexes():
    # USX.addindexes called addindexes, which wasn't imported. That one looked for chapters
    # with e.tag (the parent) and compared the number string with an int
    doc = readFile("\\id GEN test\n\\c 1\n\\p\n\\v 1 In the \\k beginning\\k* God\n"
                   "\\c 3\n\\p\n\\v 1 Then \\k \\k*\n", informat="usfm")
    doc.addindexes()
    assert [c.get("number") if c is not None else None for c in doc.chapters] == [None, "1", "1", "3"]
    assert "k.beginning" in doc.ids

def test_addorncv_empty():
    # logger wasn't defined, so an empty root raised NameError
    assert addorncv(ParentElement("usx")) == {}

@pytest.mark.parametrize("sep, res", [("\u2009", "JHN 3:7!3"), (" ", "JHN 3:7!3"), ("-", "JHN 3:7!3+1-3")])
def test_linkage_space(sep, res):
    # the spaces were a string, so "\u2000-\u200b" held - but not \u2001 to \u200a
    from test_linkages import grammar
    usfm = ('\\id JHN test\n\\c 3\n\\p\n\\v 7 This is \\za-s|aid="a001" type="comment"\\*the'
            '\\za-e|aid="a001" type="comment"\\*' + sep + "book")
    doc = readFile(usfm, informat="usfm", grammar=grammar)
    doc.canonicalise()
    assert {k: v.str(force=1) for k, v in getlinkages(doc).items()} == {("a001", "comment"): res}


# --- usxcursor.py

from usfmtc.usxcursor import getcat, USXCursor

def test_getcat_nogrammar():
    # Grammar wasn't imported, so getcat without a grammar raised NameError
    assert getcat(ParentElement("para", {"style": "s1"})) == "sectionpara"

def test_cursor_notfound():
    # fromRef gives a cursor with no element when a reference isn't found
    root = ParentElement("usx", {"version": "3.1"})
    c = USXCursor(None, "", 0)
    assert c.text(None) is None
    res = c.copy_range(root, c)
    assert res.tag == "usx" and len(res) == 0


# --- main.py

def test_usfmconv_badfile(tmp_path):
    # with several input files, one that couldn't be read went on as None and stopped the run
    from usfmtc.main import main
    outdir = tmp_path / "out"
    outdir.mkdir()
    (tmp_path / "a.xml").write_text("<usx version='3.1'><book code='GEN'", encoding="utf-8")
    (tmp_path / "b.xml").write_text("<usx version='3.1'><book code='EXO' style='id'/>"
                                    "<chapter number='1' style='c'/><para style='p'>"
                                    "<verse number='1' style='v'/>Text</para></usx>", encoding="utf-8")
    main(argv=["-q", "-o", str(outdir), str(tmp_path / "a.xml"), str(tmp_path / "b.xml")])
    assert (outdir / "b.xml").exists()


# --- usfmmodule.py

def test_usfmmodule_baddefine(tmp_path):
    # -D without = raised ValueError rather than a usage error
    from usfmtc.usfmmodule import main
    with pytest.raises(SystemExit):
        main(["-D", "novalue", str(tmp_path / "in.usfm"), str(tmp_path / "out.usfm")])


# --- validating

import os
import xml.etree.ElementTree as et

_usxrng = os.path.join(os.path.dirname(__file__), "..", "src", "usfmtc", "usx.rng")
_smallusfm = "\\id GEN test\n\\c 1\n\\p\n\\v 1 Text\n"

def test_usxconverter_outversion():
    # USXConverter only had outversion if it was passed one, and usfm_match always reads it
    doc = readFile(_smallusfm, informat="usfm")
    res = doc.outUsfm(grammar=et.parse(_usxrng), altparser=True)
    assert res.startswith("\\id GEN")

def test_relaxvalidator_state():
    # the base State had no results, which push() records, so a plain validation crashed
    from usfmtc.validating.usxparser import RelaxValidator
    doc = readFile(_smallusfm, informat="usfm")
    RelaxValidator(et.parse(_usxrng).getroot()).parse(doc.getroot())

def test_xmlgrammarparser_vars():
    # expandvars read self.vars, which XmlGrammarParser didn't have
    from usfmtc.validating.usfmgrammar import XmlGrammarParser
    p = XmlGrammarParser(None, None)
    assert p.expandvars("a${x}b") == "axb"

def test_backend_word_terminal():
    # the default text and word terminals made a Text, which doesn't exist
    from usfmtc.validating.usfmparser import UsfmParserBackend
    b = UsfmParserBackend()
    b.match("word", b.append_seq(None))


# --- diagrams (vendored railroad)

def test_railroad_optseq_inline():
    # an inline OptionalSequence read self.inlines and drew its ? into an undefined text
    import io
    import usfmtc.diagrams.railroad as rr
    d = rr.Diagram(rr.OptionalSequence("a", "b", inline=True))
    out = io.StringIO()
    d.writeSvg(out.write)
    assert ">?<" in out.getvalue()

def test_railroad_altseq_message():
    import usfmtc.diagrams.railroad as rr
    with pytest.raises(Exception, match="exactly two arguments got 1"):
        rr.AlternatingSequence("a")


# --- rnc2rng (vendored)

def test_rnctree_make_nodetree():
    # the 1.0 compatibility API made a State without its fn and src
    from usfmtc.rnc2rng import rnctree
    t = rnctree.make_nodetree(rnctree.token_list("start = element a { text }"))
    assert "<grammar" in t.toxml()

def test_debugparsergenerator_error():
    # a bad production raised NameError, as ParserGeneratorError wasn't imported
    from rply.errors import ParserGeneratorError
    from usfmtc.rnc2rng.parser import DebugParserGenerator
    with pytest.raises(ParserGeneratorError):
        DebugParserGenerator(["ID"]).production("a b c")


# Bugs found while annotating (mypy-annotations.patch)

def test_saveas_usfm30_version(tmp_path):
    from usfmtc.usfm import USX
    doc = USX.fromUsfm("\\id GEN test\n\\c 1\n\\p \\v 1 hi\n")
    doc.version = [3, 1]
    outf = tmp_path / "out.usfm"
    doc.saveAs(str(outf), outformat="usfm3.0")
    assert "\\usfm 3.1" not in outf.read_text(encoding="utf-8")

def test_rngparser_fail_at_end():
    from usfmtc.validating import rngparser as rp
    class P(rp.Parser):
        debug = False
    def fail(s):
        raise rp.NoParseError("x", s)
    class GS:
        time = 1e18
        def __call__(self):
            return ""
    with pytest.raises(rp.NoParseError):
        P(fail).parse(rp.State(GS()))

def test_findel_two_attribs():
    from usfmtc.usxcursor import _findel
    root = ParentElement("usx")
    p = ParentElement("para", attrib={"style": "p"}, parent=root)
    root.append(p)
    v = ParentElement("verse", attrib={"number": "1", "style": "v"}, parent=p)
    p.append(v)
    assert _findel(root, "verse", {"number": "1", "style": "v"}) is v

def test_getorder_repeat_group():
    from xml.etree import ElementTree as et
    from usfmtc.validating.usfmgrammar import UsfmGrammarParser, relaxns, usfmns
    for t in ("oneOrMore", "zeroOrMore", "group"):
        e = et.Element(f"{relaxns}{t}")
        et.SubElement(e, f"{relaxns}group", attrib={f"{usfmns}order": "3"})
        assert UsfmGrammarParser.getorder(None, e) == 3
