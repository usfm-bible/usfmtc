
import re
from dataclasses import dataclass
from usfmtc.xmlutils import isempty, ParentElement
from usfmtc.usfmparser import Grammar, WS, Pos
from usfmtc.reference import Ref, RefRange, _MarkerRef
import xml.etree.ElementTree as et
import logging
from typing import TYPE_CHECKING, Optional, Dict, List, Any, Tuple, Type, Union, Callable, Iterator, Generator, \
                    Sequence, cast
if TYPE_CHECKING:
    from usfmtc.usfm import USX
    from usfmtc.usxcursor import USXCursor
    from usfmtc.versification import Versification

logger = logging.getLogger(__name__)

_ElTest = Callable[[ParentElement], bool]       # a test on an element
_GrammarArg = Union[Grammar, Type[Grammar], None]   # the class does for its default categories

# This should be read from usx.rng
allpartypes = {
    'Section': """ms mse ms1 ms2 ms2e ms3 ms3e mr s s1 s2 s3 s4 s1e s2e s3e s4e sr r sp
                    sd sd1 sd2 sd3 sd4 periph iex ip mte mte1 mte2 cl cd""",
    'NonVerse': """lit cp pb p1 p2 k1 k2 rem sts qa"""
}

partypes = {e: k for k, v in allpartypes.items() for e in v.split()}

def _addvids(lastp: Optional[ParentElement], endp: ParentElement, base: Optional[ParentElement], v: str,
             endv: ParentElement, atend: bool = False) -> ParentElement:
    assert lastp is not None
    res = lastp
    lastp = lastp.getnext()
    pending: List[ParentElement] = []
    while lastp is not None:
        if lastp.tag == "chapter":
            break
        if lastp.tag not in ('para', 'table', 'row'):
            if id(lastp) == id(endp):
                break
            lastp = lastp.getnext()
            continue
        if (lastp.tag == 'para' and partypes.get(lastp.get('style', None), None) in ("Section", "NonVerse")  # type: ignore[arg-type, operator]  # None finds nothing
                or (not len(lastp) and (lastp.text is None or lastp.text.strip(WS) == ""))):
            pending.append(lastp)
        elif id(lastp) != id(endp) or atend or endp[0].tag != "verse" or (endp.text is not None and endp.text.strip(WS) != ""):
            for p in pending:
                p.set('vid', v)
            pending = []
            lastp.set('vid', v)
            res = lastp
        if id(lastp) == id(endp):
            break
        lastp = lastp.getnext()
    if id(res) == id(endp) and base is not None:
        base.addprevious(endv)
    elif res.tag == "table":
        lastr = res
        if len(res):
            while len(lastr[-1]):
                lastr = lastr[-1]
        endv.parent = lastr
        lastr.append(endv)
    else:
        endv.parent = res
        res.append(endv)
    return res

_vidblocks = ("para", "table", "row")

def _startsverse(b: et.Element) -> bool:
    """ Whether block b starts with a verse (the paragraph a \\v opens) """
    return len(b) > 0 and b[0].tag == "verse" and b[0].get("eid") is None and isempty(b.text)

_vidattribs = ("occ", "h")      # what a \\vid gives its blocks besides vid (its ref)

def _setvid(b: et.Element, ref: str, extras: Dict[str, Optional[str]]) -> None:
    b.set("vid", ref)
    for k, v in extras.items():
        if v is not None:
            b.set(k, v)
        else:
            b.attrib.pop(k, None)       # it went with the vid this replaces

def _addmsvids(root: et.Element) -> None:
    """ Sets vid (and occ, h) on the blocks a \\vid milestone gives the verse context for: the one
        it starts and those after it continuing its text, up to the next verse or chapter. Headings
        and empty paragraphs between are included only if the text continues after them. """
    ctx: Optional[Tuple[str, Dict[str, Optional[str]]]] = None     # (ref, extras) of the \vid in force
    pending: List[et.Element] = []
    for e in list(root.iter()):
        if e.tag == "chapter" or e.tag == "verse" and e.get("eid") is None:
            ctx = None
            pending = []
        elif e.tag in _vidblocks:
            if ctx is None or _startsverse(e):
                continue
            if e.tag == "para" and partypes.get(e.get("style", ""), None) in ("Section", "NonVerse") \
                    or (not len(e) and isempty(e.text)):
                pending.append(e)
                continue
            for p in pending:
                _setvid(p, *ctx)
            pending = []
            _setvid(e, *ctx)
        elif e.tag == "ms" and e.get("style") == "vid" and e.get("ref"):
            ctx = (e.get("ref", ""), {k: e.get(k) for k in _vidattribs})
            pending = []
            b = getattr(e, "parent", None)
            if b is not None and b.tag in _vidblocks and len(b) and b[0] is e and isempty(b.text):
                _setvid(b, *ctx)    # the \vid starts this block

def addesids(root: ParentElement, force: bool = False) -> Optional[ParentElement]:
    lastv: Optional[ParentElement] = None
    if root.get('version', None) is None:
        root.set('version', '3.0')
    bkel = root.find('./book')
    if bkel is None:
        return None
    bk = bkel.get('code', 'UNK').upper()
    bkel.set('code', bk)
    currchap: Union[int, str, None] = 0
    lastp: Optional[ParentElement] = None
    lastev: Optional[ParentElement] = None
    for v in cast("List[ParentElement]", list(root.iter())):     # all ParentElements
        if v.tag == "chapter":
            currchap = v.get('number')
            currverse: Union[int, str, None] = 0
            v.set('sid', "{} {}".format(bk, currchap))
            continue
        elif v.tag == "para":
            lastp = v
            continue
        elif v.tag != "verse":
            continue
        elif v.get('eid', None) is not None:
            if force:
                lastev = v
            else:
                lastv = None
            continue
        currverse = v.get('number')
        v.set('sid', "{} {}:{}".format(bk, currchap, currverse))
        if lastv is None:
            lastv = v
            continue
        eid = lastv.get('sid', None)
        if lastev is not None:
            lastev.set('eid', eid or "")
            lastev = None
        else:
            pv = v.getparent()
            assert pv is not None
            ev = pv.makeelement('verse', {'eid': eid or ""})
            pl = lastv.getparent()
            if id(pv) == id(pl):
                v.addprevious(ev) 
            else:
                assert eid is not None      # every verse got a sid above
                endp = _addvids(pl, pv, v, eid, ev)
        lastv = v
    if lastv is not None and lastp is not None:
        eid = lastv.get('sid', None)
        ev = lastv.makeelement('verse', {'eid': eid or ''})
        assert eid is not None
        _addvids(lastv.getparent(), lastp, None, eid, ev, atend=True)
    _addmsvids(root)

    lastc: Optional[ParentElement] = None
    for c in cast("List[ParentElement]", root.findall('.//chapter')):
        if lastc is not None:
            cel = c.makeelement('chapter', {'eid': lastc.get('sid', '')})
            c.addprevious(cel)
        lastc = c
    if lastc is not None:
        root.append(lastc.makeelement('chapter', {'eid': lastc.get('sid', '')}))
    return root

class RefPos:
    def __init__(self, pos: "Pos | RefPos | None", ref: Optional[Ref]) -> None:
        self.l: int = pos.l if pos is not None else 0
        self.c: int = pos.c if pos is not None else 0
        self.kw: Dict[str, Any] = pos.kw if pos is not None else {}
        self.ref = ref

def addorncv(root: ParentElement, grammar: _GrammarArg = None, curr: Optional[Ref] = None,
             factory: Type[ParentElement] = ParentElement) -> Dict[Ref, Ref]:
    if grammar is None:
        grammar = Grammar

    def istype(s: str, t: Union[str, Sequence[str]]) -> bool:
        if isinstance(t, str):
            t = [t]
        return grammar.marker_categories.get(s, "") in t

    def _addorncv_hierarchy(e: ParentElement, curr: Optional[Ref]) -> None:
        e.pos = RefPos(e.pos, curr)     # type: ignore[assignment]  # a RefPos stands in for the Pos
        for c in e:
            _addorncv_hierarchy(c, curr)

    def get_ref(bk: str, currc: Optional[int], currv: Union[str, int, None]) -> Ref:
        try:
            curr = Ref(f"{bk} {currc}:{currv}")
        except SyntaxError:
            currv = re.sub(r"[^0-9-]", "", currv)    # type: ignore[arg-type]  # an int parses; None fails here
            if not len(currv):
                currv = "0"
            try:
                curr = Ref(f"{bk} {currc}:{currv}")
            except SyntaxError:
                currv = "0"
                curr = Ref(f"{bk} {currc}:{currv}")
        return curr

    bridges: Dict[Ref, Ref] = {}
    if not len(root):
        logger.warning("root is empty!")
        return bridges
    bk = root[0].get('code') or "UNK"
    factory = factory
    sections: List[ParentElement] = []
    i = -1
    currpi = None
    for x, isin in iterusx(root):
        if not isin:
            continue
        if x.tag == 'para':
            currp = x
        p = x
        if x.parent == root:
            i += 1
        if p.tag == "chapter":
            try:
                currc: Optional[int] = int(p.get("number", 0))
            except ValueError:
                cnum = revnum.sub(r"\1", p.get("number", "0"))
                currc = int(cnum) if len(cnum) else 0
            curr = Ref(book=bk, chapter=currc, verse=0)
        elif p.tag == "para":
            if istype(p.get("style", ""), ('sectionpara', 'title')):
                sections.append(p)
            else:
                if isempty(p.text) and len(p) and p[0].tag == "verse":
                    currv = p[0].get("number", curr.last.verse if curr is not None else None)
                    currc = curr.first.chapter if curr is not None else 0
                    curr = get_ref(bk, currc, currv)
                    if curr.first != curr.last and curr.last.verse is not None and curr.last.verse < 200 and curr.first not in bridges:
                        for r in curr:
                            bridges[r] = curr
                _addorncv_hierarchy(p, curr)
                for s in sections:
                    _addorncv_hierarchy(s, curr)
                sections = []
        elif p.tag == "verse":
            if curr is not None:
                currv = p.get("number", curr.last.verse)
                currc = curr.first.chapter if curr is not None else 0
                curr = get_ref(bk, currc, currv)
                if curr.first != curr.last and curr.last.verse is not None and curr.last.verse < 200 and curr.first not in bridges:
                    for r in curr:
                        bridges[r] = curr
        if curr is not None:
            p.pos = RefPos(p.pos, curr)     # type: ignore[assignment]  # a RefPos stands in for the Pos
    for s in sections:
        _addorncv_hierarchy(s, curr)
    return bridges

def addindexes(root: ParentElement) -> Tuple[List[Optional[et.Element]], Dict[str, et.Element]]:
    """ Returns a list of chapter nodes indexed by chapter number, where a missing chapter
        has the chapter before it, and a dict of ids ("a.<aid>", "k.<key>") to nodes """
    chapters: List[Optional[et.Element]] = [None]
    ids: Dict[str, et.Element] = {}
    def keygen(s: str) -> str:
        return re.sub(r"\s", "", s)
    def donode(e: ParentElement) -> None:
        for c in e:
            if 'aid' in c.attrib:
                ids["a."+c.get('aid', '')] = c
            if c.tag == "char" and c.get("style", "") == "k":
                v = c.get("key", None) or keygen(c.text or "")
                ids["k."+v] = c
            elif c.tag == "chapter":
                m = re.match(r"\d+", c.get("number", ""))
                if m is not None:
                    n = int(m.group(0))
                    if n >= len(chapters):
                        chapters.extend([chapters[-1]] * (n - len(chapters) + 1))
                    chapters[n] = c
            donode(c)
    donode(root)
    return chapters, ids

escapes = {
    r'\n': '\n',
    r'\~': '~',
    r'\|': '|',
    r'\\' : '\\',
    '~': '\u00A0'
}

escapere = re.compile(r"(\\[n~\\|]|~)")
def add_specials(t: Optional[str], node: et.Element, parent: Optional[et.Element], istext: bool = False) -> Optional[str]:
    if t is None:
        return t
    t = escapere.sub(lambda m: escapes.get(m.group(1), m.group(1)[1:]), t)
    return t

alignments = {
    "c": "start", "cc": "centre", "cr": "end",
    "h": "start", "hc": "centre", "hr": "end"
}
_wssre = re.compile(r"^[ \t\n]+")
_wsere = re.compile(r"[ \t\n]+$")
def _stripws(s: Optional[str], atend: bool = False) -> Optional[str]:
    if s is None:
        return None
    return _wsere.sub("", s) if atend else _wssre.sub("", s)

backre = re.compile(r"\\([\\~|\"])")     # attribute escapes, as the generator writes them
def cleanup(node: ParentElement, parent: Optional[ParentElement] = None) -> None:
    if node.tag == 'para':
        # cleanup spaces at start and end of para
        i = -1
        # eid nodes are invisible for final space removal
        if len(node) and node[i].tag == 'verse' and node[i].get('eid', None) is not None and isempty(node[i].tail):
            i -= 1
        node.text = _stripws(node.text)
        if len(node) >= -i:
            if node[i].tail is not None:
                node[i].tail = _stripws(node[i].tail, atend=True)
        else:
            node.text = _stripws(node.text)
    elif node.tag in ('chapter', 'verse'):
        node.text = None
    elif node.tag == "figure":
        fig2 = node.get("_unknown_", None)      # convert USFM2 to USFM3
        if fig2 is not None:
            bits = fig2.split("|")      # \fig_DESC|FILE|SIZE|LOC|COPY|CAP|REF\fig*
            if node.text is not None and len(node.text):
                node.set("alt", node.text.strip(WS))
            for i, a in enumerate(("src", "size", "loc", "copy", "caption", "ref")):
                if i < len(bits) and len(bits[i]):
                    node.set(a, bits[i].strip(WS))
            del node.attrib["_unknown_"]
        # switch @src to @file for USX
        src = node.get("src", None)
        if src is not None:
            del node.attrib['src']
            node.set('file', src)
    # convert cell range markers into colspans
    elif node.tag == "cell":
        s = node.get("style", "")
        if "-" in s:
            start, end = s.split("-")
            startn = int(re.sub(r"\D", "", start))
            endn = int(end)
            span = endn - startn + 1
            node.set("colspan", str(span))
            node.set("style", start)
        celltype = re.sub(r"^t(.*?)\d.*$", r"\1", s)
        node.set("align", alignments.get(celltype, "start"))
    elif node.tag == "char":
        # \xt John 3:16|href="JHN 3:16"\xt* -> \ref John 3:16|loc="JHN 3:16" gen="true"\ref*
        if node.get('style', '') == "xt" and ('href' in node.attrib or 'link-href' in node.attrib) \
                and (len(node) != 1 or node.text is not None or node[0].tag != 'ref'):
            refnode = node.__class__('ref', attrib=dict(loc=node.get('href', node.get('link-href', '')), gen="true"), parent=node)
            refnode.text = node.text
            refnode[:] = node[:]
            node[:] = [refnode]
            node.text = None
            node = refnode
    # strip character escapes
    for k, v in node.attrib.items():
        node.attrib[k] = backre.sub(r"\1", v)
    #if node.text is not None:
    #    node.text = backre.sub(r"\1", node.text)
    #if node.tail is not None:
    #    node.tail = backre.sub(r"\1", node.tail)
    node.text = add_specials(node.text, node, parent)
    for c in node:
        cleanup(c, parent=node)
    node.tail = add_specials(node.tail, node, parent)

_attribre = re.compile(r'(["=|\\~/])')
_textre = re.compile(r'([=|\\~/])')

def protect(txt: Optional[str], noquote: bool = False) -> Optional[str]:
    if txt is not None:
        return (_textre if noquote else _attribre).sub(r'\\\1', txt)
    return None

unescapes = {
    "&amp;": '&',
    "&lt;": '<',
    "&gt;": '>',
    "&quot;": '"',      #' keep vim happy
    "&apos;": "'"
}

_respaces = re.compile("[\n\t\r ]+")
_renewlines = re.compile(r"[ \n]*\n[ ]*")

def strnormal(s: Optional[str], t: Optional[str], mode: int = 0) -> str:
    ''' strips whitespace according to element type and mode:
        mode & 1 strips lhs
        mode & 2 strips rhs
    '''
    if s is None:
        return ""
    res = _respaces.sub(" ", s) if t in ('para', 'char') else s
    if mode & 1 == 1:
        res = res.lstrip(WS)
    if mode & 2 == 2:
        res = res.rstrip(WS)
    if "\n" in res:
        res = _renewlines.sub("\n", res)
    for k, v in unescapes.items():
        if k in res:
            res = res.replace(k, v)
    return res

notechars = [
    "fr ft fk fqa fq fl fw fdc fp".split(),
    "xt xop xo xta xk xq xot xnt xdc".split()]

def canonicalise(node: ParentElement, endofpara: bool = False, factory: object = et, version: Optional[str] = None) -> None:
    if version is None:
        version = node.get("version", "3.0")
    # whitespace and recursion
    if node.text is not None:
        mode = 1 # if len(node) else 3
        node.text = strnormal(node.text, node.tag, mode)
    lasti = 0
    for lasti, e in enumerate(reversed(node)):
        if e.tag not in ('char', 'note'):
            break
    lasti = len(node) - 1 - lasti
    for i, c in enumerate(node):
        eop = c.tag == 'para' or (endofpara and (i == lasti) and not c.tail)
        canonicalise(c, endofpara=eop, version=version)
        if c.tail is not None:
            mode = 2 if eop or c.tag in ("para", "sidebar") else 0
            c.tail = strnormal(c.tail, c.tag, mode)
    if node.tag == "note":
        # ensure text directly in a note ends up in an ft or xt
        style = node.get("style", "")
        replace = "xt" if style in ("x", "ex") else "ft"
        if node.text is not None:
            ft = node.makeelement("char", {"style": replace})
            ft.text = node.text
            node.text = None
            node.insert(0, ft)
        inserted = 0
        for i, c in enumerate(list(node)):
            if c.tail is not None:
                ft = node.makeelement("char", {"style": replace})
                node.insert(i + inserted + 1, ft)
                inserted += 1
                ft.text = c.tail.lstrip()
                c.tail = c.tail[:len(c.tail)-len(ft.text)]
        nodes = list(node)
        i = 0
        while i < len(nodes):
            c = nodes[i]
            if c.get('style', '') not in notechars[0 if replace == "ft" else 1]:
                if i > 0 and c.getprevious().get('style', '') == replace:    # type: ignore[union-attr]  # i > 0: there is one
                    prev = c.getprevious()
                    assert prev is not None
                    prev.append(c)
                    c.parent = prev
                    if len(prev) > 1:
                        prev[-2].tail = (prev[-2].tail or "") + (prev.tail or "")
                    elif prev.tail is not None:
                        prev.text += prev.tail     # type: ignore[operator]  # a None text fails here
                    prev.tail = c.tail
                    c.tail = None
                    if i < len(nodes) - 1 and nodes[i+1].get('style', '') == replace:
                        # merge the nodes
                        c.tail = prev.tail + nodes[i+1].text   # type: ignore[operator]  # a None either side fails here
                        for n in nodes[i+1]:
                            prev.append(n)
                            n.parent = prev
                        prev.tail = nodes[i+1].tail
                        node.remove(nodes[i+1])
                        i += 1
                elif i < len(nodes) - 1 and nodes[i+1].get('style', '') == replace:
                    nodes[i+1].insert(0, c)
                    c.tail = nodes[i+1].text
                    nodes[i+1].text = None
                    c.parent = nodes[i+1]
                else:
                    ft = node.makeelement("char", {"style": replace})
                    ft.append(c)
                    c.parent = ft
                    node.insert(node.index(c), ft)
                node.remove(c)
            i += 1
    if [int(x) for x in version.split(".")] >= [3, 1] and node.tag == "char" and node.get("style", "") == "xt" \
                and len(node) == 1 and isempty(node.text) and isempty(node[0].tail) and node[0].tag == "ref":
        assert node.parent is not None
        i = node.parent.index(node)
        node.parent.insert(i, node[0])
        node[0].parent = node.parent
        node[0].attrib.pop("gen", "")
        node[0].tail = node.tail
        node.parent.remove(node)

def _sp(s: Optional[str], o: Optional[str]) -> str:
    return (s or "") + (o or "")

def regularise(node: ParentElement, ptx: bool = False, grammar: _GrammarArg = None,
               info: Dict[str, Optional[str]] = {}) -> None:
    ''' Fix common faults in USFM files, not necessary for all files:
            - Ensure space before a verse
    '''
    if grammar is None:
        grammar = Grammar
    if not len(node):
        return
    c: Optional[ParentElement] = node[0]
    while c is not None:
        assert c.parent is not None     # c is a child
        node = c.parent
        if c.tag == "chapter":
            info['c'] = c.get("number")
        if c.tag == "verse":
            info['v'] = c.get("number")
            if node.tag != "para":      # verses must be in paras
                n = node
                lastn = c
                while n.tag != "para":
                    assert n.parent is not None     # a para is above it
                    j = n.index(lastn)
                    k = n.parent.index(n)
                    nc = n.copy(parent=n.parent, children=False)
                    nc.text = lastn.tail
                    nc.tail = n.tail
                    n.tail = None
                    lastn.tail = None
                    for ne in cast("List[ParentElement]", n[j+1:]):
                        n.remove(ne)
                        nc.append(ne)
                        ne.parent = nc
                    n.remove(lastn)
                    n.parent.insert(k+1, lastn)
                    lastn.parent = n.parent
                    n.parent.insert(k+2, nc)
                    lastn = n
                    n = n.parent
                node = c.parent
            lastc = c.getprevious()
            if lastc is not None and (lastc.tail is None or not lastc.tail.endswith(" ")):
                lastc.tail = _sp(lastc.tail, " ")
            elif lastc is None and (node.text is None or not node.text.endswith(" ")):
                node.text = _sp(node.text, " ")
        s = c.get("style", None)
        if ptx:
            if grammar.marker_categories.get(s, None) in ("footnotechar", "crossreferencechar"):  # type: ignore[arg-type, operator]  # None finds nothing
                c.set("closed", "false")
            if c.tag == "ref":
                c.set("gen", "true")
        regularise(c, ptx=ptx, grammar=grammar, info=info)
        if c not in c.parent:
            break
        c = c.getnext()
            
def clear_empties(node: ParentElement, ptx: Optional[bool] = None, grammar: _GrammarArg = None) -> None:
    if not len(node):
        return
    c: Optional[ParentElement] = node[0]
    while c is not None:
        assert c.parent is not None     # c is a child
        node = c.parent
        cn = c.getnext()
        nextisb = (cn is not None and cn.get("style", "") == "b") or c.get("style", "") == "b"
        if c.tag in ("char", "para") and not len(c) and isempty(c.text) and not any(1 for k in c.attrib.keys() if k not in ("style", "closed")) and not nextisb:
            if c.tail is not None:
                p = c.getprevious()
                if p is None:
                    node.text = _sp(node.text, c.tail)
                else:
                    p.tail = _sp(p.tail, c.tail)
            n = c.getnext()
            node.remove(c)
            c = n
            if c is None:
                break
        else:
            clear_empties(c, ptx=ptx, grammar=grammar)
            assert c.parent is not None
            if c not in c.parent:
                break
            c = c.getnext()


def attribnorm(d: Dict[str, str]) -> Dict[str, str]:
    banned = ('closed', 'status', 'vid', 'version')
    return {k: strnormal(v, None) for k, v in d.items() if k not in banned and not k.startswith(" ") and v is not None and len(v)}

def listWithoutChapterVerseEnds(node: et.Element) -> List[et.Element]:
    nodeList = []
    for child in node:
        if (child.tag != "verse" and child.tag != "chapter") or child.get("eid") is None:
            nodeList.append(child)
    return nodeList

def etCmp(a: et.Element, b: et.Element, at: Optional[str] = None, bt: Optional[str] = None, verbose: bool = False,
          endofpara: bool = False, print: Callable[..., object] = print) -> bool:
    """ Compares two nodes for debug purposes. Prints any differences of interest. """
    aattrib = attribnorm(a.attrib)
    battrib = attribnorm(b.attrib)
    if a.tag != b.tag or aattrib != battrib:
        if verbose:
            print("tag or attribute: ", a, aattrib, b, battrib)
        return False
    mode = 1 if len(a) else 3
    if strnormal(a.text, a.tag, mode) != strnormal(b.text, b.tag, mode):
        if verbose:
            print("text or tag: ", a.text, a.tag, b.text, b.tag)
        return False
    lista = listWithoutChapterVerseEnds(a)
    listb = listWithoutChapterVerseEnds(b)
    if len(lista) != len(listb):
        if verbose:
            print("length mismatch: ", len(lista), len(listb))
            commonIndex = min(len(lista), len(listb)) - 1
            if commonIndex >= 0:
                print(f'item {commonIndex} in a: {lista[commonIndex]}')
                print(f'item {commonIndex} in b: {listb[commonIndex]}')
            if len(lista) > len(listb):
                print("first item in a not in b: ", lista[len(listb)])
            else:
                print("first item in b not in a: ", listb[len(lista)])
        return False
    lasti = 0
    for lasti, e in enumerate(reversed(lista)):
        if e.tag not in ('char', 'note'):
            break
    lasti = len(lista) - 1 - lasti
    for i, (ac, bc) in enumerate(zip(lista, listb)):
        act = a.tag if a is not None else None
        bct = b.tag if b is not None else None
        eop = a.tag == 'para' or endofpara and (i == lasti) 
        if not etCmp(ac, bc, act, bct, verbose=verbose, endofpara=eop):
            if verbose:
                print("child mismatch {}, {} [{}]: ".format(str(ac), str(bc), i))
            return False
        mode = 2 if eop or a.tag != "char" else 0
        if strnormal(ac.tail, act, mode) != strnormal(bc.tail, bct, mode):
            if verbose:
                print("tail or attributes: \"{}\", \"{}\" (at end of para={})".format(strnormal(ac.tail, act, mode), strnormal(bc.tail, bct, mode), str(eop)))
            return False
    return True


def iterusx(root: ParentElement, parindex: Optional[int] = 0, start: Union[ParentElement, _ElTest, None] = None,
            until: Union[ParentElement, _ElTest, None] = None, untilafter: bool = False, blocks: Sequence[str] = [],
            unblocks: bool = False, filt: Sequence[Callable[[ParentElement, bool], bool]] = [],
            grammar: Optional[Grammar] = None, prune: Optional[_ElTest] = None) -> Iterator[Tuple[ParentElement, bool]]:
    """ Iterates over root yielding a node and whether we are in or after (isin) the node. Once until is hit,
        iteration stops. The node matching until is entered if untilafter is True
        otherwise it is not yielded.  blocks prunes any node whose
        style has a category listed in blocks. The test is inverted if unblocks is True.
        prune is a function that tests whether to prune a node. A pruned node is not
        entered, but what follows it (isin False) is still yielded.
        filt is a list of functions that all must pass for the value to be yielded.
        until may be a function that tests a node for it being the last node. """
    # the annotations of these nested functions are quoted: iterusx is called often,
    # and an unquoted one is evaluated on every call
    def makefn(b: "Union[ParentElement, _ElTest, None]") -> _ElTest:
        if b is None:
            return lambda e: False
        elif callable(b):
            return b
        else:
            return lambda e: e == b

    if not len(filt):
        def test(e: ParentElement, isin: bool) -> bool:
            return True
    else:
        def test(e: ParentElement, isin: bool) -> bool:
            for f in filt:
                if not f(e, isin):
                    return False
            return True
    if len(blocks) and grammar is None:
        grammar = Grammar()

    untilfn = makefn(until)
    startfn = makefn(start)
    prunefn = prune or (lambda e: False)

    def category(s: str) -> str:
        assert grammar is not None      # set when there are blocks, which call this
        s = grammar.parsetag(s)
        return grammar.marker_categories.get(s, "")

    def runiter(root: ParentElement, parindex: "Optional[int]" = None,
                started: bool = True) -> "Generator[Tuple[ParentElement, bool], None, Tuple[bool, bool]]":
        juststarted = False
        if parindex is None:
            if not started and startfn(root):
                started = True
                juststarted = True
            if started:
                if not juststarted and not untilafter and untilfn(root):
                    return (started, True)
                elif test(root, True):
                    yield root, True
        roots = cast("List[ParentElement]", root[:] if parindex is None else root[parindex:])
        finished = False
        for c in roots:
            if (not len(blocks) or ((category(c.get('style', '')) in blocks) ^ (not unblocks))) \
                    and not prunefn(c):
                started, finished = yield from runiter(c, started=started)
            if finished:
                return (started, True)
            if started and test(c, False):
                yield c, False
            if (started and untilafter and untilfn(c)):
                return (started, True)
        return (started, False)

    yield from runiter(root, parindex=parindex, started=start is None)

def _sectionref(el: ParentElement, cref: Ref, grammar: Grammar) -> Ref:
    assert el.parent is not None
    start = el.parent.index(el)
    l = len(el.parent)
    cref.mrkrs = [_MarkerRef(el.get("style", ""), 0, 1)]
    for i in range(start+1, l):
        p = el.parent[i]
        if p.tag != 'para':
            continue
        s = p.get("style", "")
        if grammar.marker_categories.get(s, "") != "versepara":
            continue
        if not isempty(p.text) or not len(p):
            return cref
        v = p[0]
        if v.tag != "verse":
            return cref
        n = revnum.sub(r"\1", v.get("number", "0"))
        cref.verse = int(n)
        cref.word = None
        cref.char = None
        return cref
    return cref

_wordspacere = re.compile("([\u0020\n\u00a0\u1680\u2000-\u200b\u202f\u205f\u3000]+)")     # the spaces between words

def _wlen(t: str, w: Optional[int], c: Optional[int], atfirst: bool = False) -> Tuple[int, int]:
    w = w or 0
    c = c or 0
    win = w
    cin = c
    b = _wordspacere.split(t)
    bin = b[:]
    if not len(b[0]):
        if w > 0 and c > 0:
            w += 1
            c = 0
        b = b[2:]
    elif w == 0:
        w = 1
    elif atfirst and c > 0:
        w += 1
        c = 0

    if len(b) and not len(b[-1]):
        b = b[:-2]
        finalspace = True
    else:
        finalspace = False

    if len(b):
        wc = (len(b) + 1) // 2
        cc = len(b[-1])
        if finalspace:
            w += wc
            c = 0
        else:
            w += wc - 1
            c = cc + (0 if wc > 1 else c)
    if w < win or w == win and c < cin:
        print(f"{win}+{cin} {bin} ({atfirst=}) -> {w},{c} {b=}")
    return (w, c)

def _extendlen(curr: Ref, txt: Optional[str], atfirst: bool = False) -> None:
    if txt is not None and len(txt):
        # sc = str(curr)
        w, c = _wlen(txt, curr.getword(), curr.getchar(), atfirst=atfirst)
        curr.setword(w)
        curr.setchar(c)
        # print(f"{sc} -> {curr}")

revnum = re.compile(r"^\D*(\d+)(\D.*?)$")       # return the first number

def iterusxref(root: ParentElement, startref: Optional[Ref] = None, book: Optional[str] = None,
               grammar: Optional[Grammar] = None, skiptest: Optional[_ElTest] = None,
               **kw: Any) -> Iterator[Tuple[ParentElement, bool, Union[Ref, RefRange]]]:
    """ Iterates root as per iterusx yielding a RefRange that expresses the start
        and end of the text (text or tail) for the eloc. Yields eloc, ref """ 
    if grammar is None:
        grammar = Grammar()
    if startref is None:
        startref = Ref(book=book, chapter=0, verse=0, word=0, char=0)
        prev = root.getprevious_sibling()
        while prev is not None:
            if prev.tag == "verse" and startref.verse is None:
                startref.verse = prev.get("number", "")  # type: ignore[assignment, arg-type]  # known: a str
                prev = prev.parent  # go up to the paragraph
                assert prev is not None
            elif prev.tag == "chapter":
                startref.chapter = prev.get("number", "")    # type: ignore[assignment, arg-type]  # known: a str
                break
            prev = prev.getprevious_sibling()
    lastref: Union[Ref, RefRange] = startref
    atfirst = True
    notestack: List[Ref] = []
    pcounts: Dict[str, int] = {}
    for eloc, isin in iterusx(root, grammar=grammar, **kw):
        if isin:
            if eloc.tag in ("verse", "chapter"):
                curr = lastref.last.copy()
                n = revnum.sub(r"\1", eloc.get("number", "0"))
                try:
                    vn = int(n)
                except ValueError:
                    vn = 0
                setattr(curr, eloc.tag, vn)
                curr.word = 0
                curr.char = 0
                curr.mrkrs = None
                pcounts = {}
            elif eloc.tag == "note" and eloc != kw.get('start', None):
                notestack.append(lastref.last)
                curr = lastref.last.copy()
                if curr.mrkrs is None:
                    curr.mrkrs = []
                curr.mrkrs.append(_MarkerRef(eloc.get("style", ""), 0, 0))
                curr.word = None
                curr.char = None
            else:
                curr = None
            if eloc.tag in ("para", ):
                # deal with section heads and lookahead for the reference
                s = eloc.get("style", "")
                pcounts[s] = pcounts.get(s, 0) + 1
                if grammar.marker_categories.get(s, "") == "sectionpara":
                    lastref = _sectionref(eloc, lastref.last.copy(), grammar)
                atfirst = True
                if lastref.last.getchar() > 0:
                    lastref = RefRange(lastref.first, lastref.last.copy())
                    lastref.last.setword(lastref.last.getword() + 1)
                    lastref.last.setchar(0)
                if lastref.mrkrs and len(lastref.mrkrs) and lastref.mrkrs[0].mrkr in pcounts:
                    lastref.mrkrs[0].mrkr = s
                    lastref.mrkrs[0].index = pcounts[s]
                else:
                    # on a RefRange these set its own attributes, which hide those of its ends
                    lastref.mrkrs = [_MarkerRef(s, pcounts[s], 1)]     # type: ignore[union-attr]
                    lastref.word = None     # type: ignore[union-attr]
                    lastref.char = None     # type: ignore[union-attr]
            if eloc.text is not None and len(eloc.text):
                if curr is None:
                    curr = lastref.last.copy()
                if curr.getchar() > 0 and (skiptest is None or not skiptest(eloc.getnext())):   # type: ignore[arg-type]  # None when eloc is last
                    w = curr.getword()
                    curr.setword(w + 1)
                    curr.setchar(0)
                _extendlen(curr, eloc.text, atfirst=True)
                cref: Union[Ref, RefRange] = RefRange(lastref.last, curr, test=False)
            elif curr is not None:
                cref = RefRange(lastref.last, curr, test=False)
            else:
                cref = lastref.last
        else:
            if eloc.tag == "note":
                if not len(notestack):
                    return
                curr = notestack.pop().copy()
            elif eloc.tag == "para":
                curr = lastref.last.copy()
                curr.mrkrs = []
            else:
                curr = lastref.last.copy()
            if eloc.tail is not None and len(eloc.tail):
                natfirst = skiptest is not None and skiptest(eloc)
                _extendlen(curr, eloc.tail, atfirst=not natfirst)
                cref = RefRange(lastref.last, curr)
            else:
                cref = curr
        yield (eloc, isin, cref)
        lastref = cref

def vnumin(s: str, v: int, base: Ref) -> Optional[bool]:
    b = base.copy()
    b.verse = None
    b.subverse = None
    b.word = None
    b.char = None
    b.mrkrs = None
    r = Ref(str(b)+":"+s)
    if v >= r.first.verse and v <= r.last.verse:   # type: ignore[operator]  # a verse range has verses
        return True
    return None

def _addoblink(res: Dict[Tuple[str, str], Union[Ref, RefRange]], cref: Ref, tid: str, ttype: str) -> None:
    k = (tid, ttype)
    r = cref.copy()
    if k in res:
        oldr = res[k]
        if oldr.first != oldr.last:
            oldr.last = r       # type: ignore[misc]  # a RefRange: a Ref's first and last are the same
        elif oldr.last == r:
            if r.getchar(None) is not None and oldr.first.getchar(None) is None:
                oldr.first.setchar(1)
                res[k] = RefRange(oldr.first, r)
        else:
            try:
                res[k] = RefRange(oldr.first, r)
            except ValueError:
                pass
    else:
        res[k] = r

# the spaces that can end a word span
_linkspaces = set("\u0020\n\u00a0\u1680\u202f\u205f\u3000") | {chr(c) for c in range(0x2000, 0x200c)}

def getlinkages(usx: "USX") -> Dict[Tuple[str, str], Union[Ref, RefRange]]:
    res: Dict[Tuple[str, str], Union[Ref, RefRange]] = {}
    for eloc, isin, cref in iterusxref(usx.getroot(), book=usx.book, skiptest=lambda e:e.tag=="ms" and e.get("style","").startswith("za")):
        if not isin:
            s = eloc.get("style", "")
            if eloc.tag == "ms" and s.startswith("za"):
                assert eloc.parent is not None
                i = eloc.parent.index(eloc)
                lref = cref.first.copy()
                key = (eloc.get("aid", ""), eloc.get("type", "unk"))
                # spot word spans
                if s == "za-s" and cref.first.getchar() == 0:
                    lref.setchar(None)
                elif s == "za-e" and (not eloc.tail or eloc.tail[0] in _linkspaces) \
                        and (key not in res or res[key].getchar(None) is None):
                    lref.setchar(None)
                _addoblink(res, lref, *key)
                if i == 0:
                    if eloc.parent.text is None:
                        eloc.parent.text = eloc.tail
                    elif eloc.tail is not None:
                        eloc.parent.text += eloc.tail
                elif eloc.parent[i-1].tail is None:
                    eloc.parent[i-1].tail = eloc.tail
                elif eloc.tail is not None:
                    eloc.parent[i-1].tail += eloc.tail     # type: ignore[operator]  # not None: tested above
                eloc.parent.remove(eloc)
    return res

def insertlinkages(usx: "USX", links: Sequence[Tuple[Ref, str, bool, str, str]]) -> None:
    ''' links = [(ref, mrkr, atend, id, type)] '''
    from usfmtc.usxcursor import USXCursor
    for l in links:
        loc = USXCursor.fromRef(l[0], usx, atend=l[2], skiptest=lambda e:e.tag=="ms" and e.get("style","").startswith("za"))
        _insertoblink(loc, l[1], l)

def _insertoblink(linkloc: "USXCursor", tag: str, linfo: Tuple[Ref, str, bool, str, str]) -> None:
    el = linkloc.el
    if el is None:
        return
    newel = el.makeelement("ms", {"style": tag, "aid": linfo[3]})
    if linfo[4] != "unk":
        newel.set("type", linfo[4])
    if linkloc.attrib == " text":
        assert el.text is not None      # the cursor is in it
        newel.tail = el.text[linkloc.char:]
        el.text = el.text[:linkloc.char]
        el.insert(0, newel)
    else:   # tail
        assert el.tail is not None and el.parent is not None
        newel.tail = el.tail[linkloc.char:]
        el.tail = el.tail[:linkloc.char]
        newel.parent = el.parent
        el.parent.insert(el.parent.index(el)+1, newel)

def _getref(e: ParentElement, book: Optional[str], lastchap: Optional[int] = 0) -> Ref:
    refstr = e.get("sid", None)
    if refstr is None:
        num = e.get("number", "0")
        if e.tag == "verse":
            ref = Ref(f"{book} {lastchap}:{num}")
        else:
            ref = Ref(book=book, chapter=num, verse=0)
    else:
        ref = Ref(refstr)
    return ref

def _list_insert(arr: List[int], k: int, v: int, default: int=0) -> None:
    if k >= len(arr):
        arr += [default] * (k - len(arr) + 1)
    arr[k] = v

def reversify(usx: "USX", srcvrs: "Versification", tgtvrs: Optional["Versification"], reverse: bool = False,
              keep: bool = False, chnums: bool = False) -> None:
    ''' Reversifies a text from one versification to another. It is limited to
        the same text order as the original. reverse swaps src and tgt (only tgtvrs
        can be None). keep says to insert \\vp for changed verses. chnums says
        if keep then insert the chapter if the chapter of the source is different
        from the target. '''
    def isptype(e: et.Element, s: str) -> bool:
        return e.tag == "para" and usx.grammar.marker_categories.get(e.get("style", ""), None) == s

    if tgtvrs is not None and srcvrs.issame_map(tgtvrs):
        return              # identical, nothing to do
    root = usx.getroot()
    bk = usx.book
    results: List[ParentElement] = []
    chapters = [-1]
    for i, e in enumerate(root):
        if e.tag == "chapter":
            _list_insert(chapters, int(e.get("number", "0")), i, default=-1)
    curr: Union[Ref, RefRange] = Ref(None)
    currc: Optional[int] = 0
    skipverse = False
    skippara = -1
    for i, pe in enumerate(root):
        if pe.tag == "chapter":
            ref = _getref(pe, bk)
            if ref is None:
                continue
            currc = ref.chapter
            oref = srcvrs.remap(ref, tgtvrs, reverse=reverse)
            if oref.first.verse > 0:     # type: ignore[operator]  # a chapter ref has verse 0, mapped
                for e in cast("List[ParentElement]", root[i+1:]):
                    if isptype(e, "versepara"):
                        if isinstance(oref, RefRange):
                            vnum = "{}{}-{}{}".format(oref.first.verse, oref.first.subverse or "", oref.last.verse, oref.last.subverse or "")
                        else:
                            vnum = "{}{}".format(oref.verse, oref.subverse or "")
                        newv = e.makeelement("verse", {"style": "v", "number": vnum})   # , "ssid": str(oref)})
                        if keep:
                            newv.set("pubnumber", "")
                        newv.tail = e.text
                        e.text = None
                        e.insert(0, newv)
                        skipverse = True
                        break
            for j, e in enumerate(cast("List[ParentElement]", root[i+1:])):
                if not isptype(e, "sectionpara") and any(x.tag == "verse" for x in e):
                    skippara = i + 1 + j
                    break
            continue
        oldpe = pe
        for ve in pe:
            if ve.tag != "verse":
                continue
            ref = _getref(ve, bk, lastchap=currc)
            if ref is None:
                continue
            oref = srcvrs.remap(ref, tgtvrs, reverse=reverse)
            # insert a chapter?
            if curr.book is None or oref.chapter > curr.chapter:     # type: ignore[operator]  # verse refs have chapters
                ive = pe.index(ve)
                if ive != 0 or (pe.text and pe.text.strip() != ''):
                    newpe = root.makeelement(pe.tag, pe.attrib, pos=pe.pos)
                    newpe.text = pe.text
                    pe.text = None
                    oldpe = pe.copy()
                    for j in range(ive):
                        newpe.append(pe[j])
                    for j in range(ive-1, -1, -1):
                        oldpe.remove(oldpe[j])
                    results.append(newpe)
                if oref.chapter >= len(chapters) or chapters[oref.chapter] == -1:     # type: ignore[operator, index]  # has a chapter
                    newc = root.makeelement("chapter", {"style": "c", "number": str(oref.chapter)}, pos=pe.pos)
                    results.append(newc)
                else:
                    s = chapters[oref.chapter]     # type: ignore[index]  # has a chapter
                    for e in cast("List[ParentElement]", root[s:]):
                        if e.tag == "chapter" or isptype(e, "sectionpara") \
                                    or isptype(e, "versepara") and not any(x.tag == "verse" for x in e):
                            results.append(e)
                        else:
                            break
            if skipverse:
                skipverse = False
                curr = ref      # ref has been inserted mapped by the chapter
                continue
            if curr.book is not None and oref == curr and (not keep or oref.verse == 0):
                if ve.tail:
                    ive = pe.index(ve)
                    if ive > 0:
                        pe[ive-1].tail = (pe[ive-1].tail or "") + ve.tail
                    else:
                        pe.text = (pe.text or "") + ve.tail
                pe.remove(ve)
            elif oref.verse != ref.verse  or oref.subverse != ref.subverse:
                ve.set("number", str(oref.verse))
                if 'ssid' in ve.attrib:
                    ve.set("ssid", str(oref))
                if keep and ref.verse != 0:
                    if chnums and oref.chapter != ref.chapter:
                        ve.set("pubnumber", "{}:{}".format(ref.chapter, str(ref.verse)+(ref.subverse or "")))
                    else:
                        ve.set("pubnumber", str(ref.verse)+(ref.subverse or ""))
            curr = oref
        if i >= skippara:
            results.append(oldpe)

    for c in list(root):
        root.remove(c)
    for c in results:
        root.append(c)
