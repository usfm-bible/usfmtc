
import re
import xml.etree.ElementTree as et
from typing import IO, TYPE_CHECKING, Any, Callable, Iterator, SupportsIndex, cast, overload
from usfmtc.usfmparser import WS, Pos
if TYPE_CHECKING:
    from typing_extensions import Self     # typing.Self is 3.11+; only the type checker reads this

class ParentElement(et.Element):
    """ An Element that knows its parent and where in the source it came from. All the
        elements in a tree are ParentElements. """
    parent: "ParentElement | None"
    pos: Pos | None
    unknown: bool       # set (True) on an unknown marker's element by the parser

    def __init__(self, tag: str, attrib: dict[str, str] = {}, parent: "ParentElement | None" = None,
                 pos: Pos | None = None) -> None:
        et.Element.__init__(self, tag, attrib)
        self.parent = parent
        self.pos = pos

    def __iter__(self) -> Iterator["ParentElement"]:
        """ The children, as they are when iteration starts. Element has no __iter__,
            so without this a subclass iterates through a slow __getitem__ call per child;
            self[:] gets them all in one go, about 5 times faster """
        return iter(cast("list[ParentElement]", self[:]))

    if TYPE_CHECKING:       # children are ParentElements too; no cost at run time
        @overload
        def __getitem__(self, key: SupportsIndex, /) -> "ParentElement": ...
        @overload
        def __getitem__(self, key: slice, /) -> list[et.Element]: ...     # list is invariant
        def __getitem__(self, key: SupportsIndex | slice, /) -> "ParentElement | list[et.Element]": ...

    def append(self, e: "ParentElement") -> None:   # type: ignore[override]  # children are ParentElements
        super().append(e)
        if e.parent is None:
            e.parent = self         # capture the hiearchy when coming from et.parse

    def makeelement(self, tag: str, attrib: dict[str, str], pos: Pos | None = None) -> "Self":
        return self.__class__(tag, attrib, parent=self, pos=pos or self.pos)

    def __str__(self) -> str:
        return "{}[{}]".format(self.tag, " ".join('@{}="{}"'.format(k, v) for k, v in self.attrib.items()))

    def __repr__(self) -> str:
        p = repr(self.parent) if self.parent is not None else ""
        return "{}/{}".format(p, str(self))


    def copy(self, deep: bool = False, parent: "ParentElement | None" = None,
             factory: "Callable[..., ParentElement] | None" = None, children: bool = True) -> "ParentElement":
        tf = factory or self.__class__
        res = tf(self.tag, attrib=self.attrib, parent=parent, pos=self.pos)
        res.text = self.text
        res.tail = self.tail
        for a in ("textpos", "tailpos", "unknown"):   # where the parser found text and tail, unknown marker
            if hasattr(self, a):
                setattr(res, a, getattr(self, a))
        if children:
            for e in self:
                res.append(e.copy(deep=deep, parent=res, factory=factory) if deep else e)
        return res

    def _getindex(self) -> "tuple[int, ParentElement | None]":
        ''' Finds my index in my parent, returning both '''
        if self.parent is None:
            return -1, None
        return self.parent[:].index(self), self.parent

    def index(self, o: "ParentElement") -> int:
        # self[:] gives the children as a list far faster than list(self) does
        return self[:].index(o)

    def getprevious(self) -> "ParentElement | None":
        ''' Returns the previous element with the same parent, if any '''
        i, parent = self._getindex()
        return parent[i-1] if parent is not None and i > 0 else None

    def getnext(self) -> "ParentElement | None":
        ''' Returns the next element with the same parent, if any '''
        i, parent = self._getindex()
        return parent[i+1] if parent is not None and i < len(parent) - 1 else None
        
    def getnext_sibling(self) -> "ParentElement | None":
        ''' Returns the next element, while going up and down the hierarchy.
            Notice that any text at the start of an element stops any hierarchy descent '''
        i, parent = self._getindex()
        if parent is None:
            return None
        if i < len(parent) - 1:
            return parent[i+1]
        while parent is not None and i == len(parent) - 1:
            i, parent = parent._getindex()
        while parent is not None and isempty(parent.text) and len(parent):
            parent = parent[0]
        return parent

    def getprevious_sibling(self) -> "ParentElement | None":
        ''' Returns the previous element, while going up and down the hierarchy
            Notice that any text after an element stops any hierarchy descent '''
        i, parent = self._getindex()
        if parent is not None and i > 0:
            return parent[i-1]
        while parent is not None and i == 0:
            i, parent = parent._getindex()
        while parent is not None and isempty(parent.tail) and len(parent):
            parent = parent[-1]
        return parent
        
    def addprevious(self, el: "ParentElement") -> None:
        ''' Inserts el before the current element in the same parent '''
        i, parent = self._getindex()
        if parent is not None:
            el.parent = parent
            parent.insert(i, el)

    def addnext(self, el: "ParentElement") -> None:
        i, parent = self._getindex()
        if parent is not None:
            el.parent = parent
            parent.insert(i+1, el)

    def getparent(self) -> "ParentElement | None":
        ''' Returns the parent '''
        return self.parent


def parsexml(infile: str | IO[str] | IO[bytes]) -> et.ElementTree:
    """ Parses an xml file into a tree of ParentElements """
    tb = et.TreeBuilder(element_factory=ParentElement)
    parser = et.XMLParser(target=tb)
    res = et.ElementTree()
    res.parse(infile, parser)
    return res

def writexml(outf: IO[str], root: et.Element) -> None:
    outf.write('<?xml version="1.0" encoding="utf-8"?>\n')
    qnames, ns = et._namespaces(root, None)     # type: ignore[attr-defined]  # private, as the serialiser it mirrors
    _serialize_xml(outf.write, root, qnames, ns, True)
    outf.write("\n")

escapes = {
    '&': "&amp;",
    '<': "&lt;",
    '>': "&gt;",
    '"': "&quot;",
    "'": "&apos;"
}
def usfmToUsxEscapes(s: str) -> str:
    for k, v in escapes.items():
        if k in s:
            s = s.replace(k, v)
    return s
    

def _serialize_xml(write: Callable[[str], object], elem: et.Element, qnames: dict[str, str | None],
                   namespaces: dict[str, str] | None, short_empty_elements: bool, **kwargs: Any) -> None:
    text = elem.text
    tag = qnames[elem.tag]
    if tag is None:
        if text:
            write(usfmToUsxEscapes(text))
        for e in elem:
            _serialize_xml(write, e, qnames, None, short_empty_elements)
    else:
        write("<" + tag)
        items = list(elem.items())
        if items or namespaces:
            if namespaces:
                for v, k in sorted(namespaces.items(), key=lambda x: x[1]):  # sort on prefix
                    if k:
                        k = ":" + k
                    write(" xmlns%s=\"%s\"" % (k, usfmToUsxEscapes(v)))
            for k, v in items:
                if not k.startswith(" ") and v is not None:
                    v = usfmToUsxEscapes(v)
                    write(" %s=\"%s\"" % (qnames[k], v))
        if text or len(elem) or not short_empty_elements:
            write(">")
            if text:
                write(usfmToUsxEscapes(text))
            for e in elem:
                _serialize_xml(write, e, qnames, None, short_empty_elements)
            write("</" + tag + ">")
        else:
            write(" />")
    if elem.tail:
        write(usfmToUsxEscapes(elem.tail))

def prettyxml(node: et.Element, last: et.Element | None = None, indent: str = "", width: int = 2) -> None:
    if node.tag in ('para', 'sidebar', 'table', 'chapter', 'usx', 'book'):
        if last is not None:
            last.tail = (last.tail or "").rstrip(WS) + "\n" + indent
        indent += " " * width
    last = None
    for e in node:
        prettyxml(e, last=last, indent=indent, width=width)
        last = e

def isempty(s: str | None) -> bool:
    if s is None:
        return True
    if any(c not in " \t\n" for c in s):
        return False
    return True

def hastext(self: et.Element, isin: bool) -> bool:
    if not isin:
        return not isempty(self.tail)
    else:
        return not isempty(self.text)
