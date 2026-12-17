
import re
import xml.etree.ElementTree as et
from typing import Any, Callable, Container, Iterator, Optional, TextIO
from usfmtc.reference import Ref, RefRange
from usfmtc.usfmparser import WS, Grammar

def usvout(m: re.Match[str]) -> str:
    u = ord(m.group(1))
    if u > 0xFFFF:
        return "\\U{:08X}".format(u)
    else:
        return "\\u{:04X}".format(u)

_reesc = re.compile(r'([\\|~]|//)')
_reatt = re.compile(r'([\\|"])')
def attribescaped(s: str, escapes: str) -> str:
    return escaped(s, escapes, reg=_reatt, notilde=True)

def escaped(s: str, escapes: str, reg: Optional[re.Pattern[str]] = None, notilde: bool = False) -> str:
    res = (reg or _reesc).sub(r'\\\1', s)
    if not notilde:
        res = res.replace("\u00A0", "~")
    if escapes:
        res = re.sub(r'([{}])'.format(escapes), usvout, res)
    return res

def proc_start_ms(el: Any, tag: str, pref: str, emit: Callable[..., None], ws: str, escapes: str, version: list[int]) -> None:
    if "style" not in el.attrib:
        return
    extra = ""
    if version < [3, 2]:
        if "altnumber" in el.attrib:
            extra += " \\{0}a {1}\\{0}a*".format(pref, el.get("altnumber"))
        if "pubnumber" in el.attrib:
            extra += " \\{0}p {1}{2}".format(pref, escaped(el.get("pubnumber"), escapes), "\n" if pref == "c" else "\\"+pref+"p*")
        emit("\\{0} {1}{2}{3}".format(el.get("style"), el.get("number"), extra, ws))
    else:
        emit("\\{}".format(el.get("style")))
        append_attribs(el, emit, init=True)
        emit(" {0}{1}{2}".format(el.get("number"), extra, ws))

excludes = ["style", "status", "caller", "number", "code", "version"]

def append_attribs(el: Any, emit: Callable[..., None], attribmap: dict[str, str] = {}, tag: Optional[str | tuple[str, str]] = None,
                   nows: bool = False, escapes: str = "", init: bool = False, excludes: list[str] = excludes) -> None:
    s = el.get('style', el.tag)
    if tag is not None and type(tag) != tuple:
        tag = (tag, tag)  # type: ignore[assignment]  # type() != tuple does not narrow tag to str
    at_start = tag is None and not nows
    if tag is None:
        l = list(el.attrib.items())
    elif tag[1] not in el.attrib:
        return
    else:
        l = [(tag[0], el.get(tag[1], ""))]
    l = [(k, v) for k,v in l if k not in excludes and not k.startswith(" ")]
    if not len(l):
        return
    final = "|" if init else ""
    if len(l) == 1 and l[0][0] in (attribmap.get(s, ''), "_unknown_"):     # _unknown_: the default attribute of an unknown marker
        emit("|"+attribescaped(l[0][1], escapes)+final)
    else:
        attribs = ['{0}="{1}"'.format(k, attribescaped(v, escapes)) for k,v in l]
        if len(attribs):
            emit("|"+" ".join(attribs)+final)

def get(el: Any, k: str) -> Any:
    return el.get(k, "")

_renewline = re.compile(r"\s*\n\s*")     # a newline and the space around it

class Emitter:
    def __init__(self, outf: TextIO, escapes: str, notilde: bool = False) -> None:
        self.outf = outf
        self.escapes = escapes
        self.notilde = notilde
        self.last: Optional[str] = None        # the last character written

    def __call__(self, s: Optional[str], text: bool = False) -> None:
        if s is None:
            return
        if "\n" in s:
            s = _renewline.sub("\n", s)
        if text:
            s = escaped(s, self.escapes, notilde=self.notilde)
        self.outf.write(s)
        if len(s):
            self.last = s[-1]

    def tag(self, e: Any, sep: str = " ", prefix: str = "") -> None:
        s = e.get('style', '')
        if s is not None and len(s):
            if "colspan" in e.attrib:
                try:
                    b = int(re.sub(r"^\D+", "", s))
                    end = b + int(e.get('colspan')) - 1
                except ValueError:
                    b = 0
                    end = 0
                if end > 0:
                    s = "{}-{}".format(s, end)
            self("\\{0}{1}".format(prefix+s, sep))

def iterels(el: Any, events: Container[str]) -> Iterator[tuple[str, Any]]:
    if 'start' in events:
        yield ('start', el)
    for c in el:
        yield from iterels(c, events)
    if 'end' in events:
        yield ('end', el)

def _isnextref(cref: Ref, ref: Ref | RefRange, e: Any) -> bool:
    if ref.chapter == cref.chapter:
        return ref.verse == cref.verse or ref.verse == cref.verse + 1  # type: ignore[operator]  # a None verse fails, as before
    else:       # a new chapter needs a \c first, which sets cref.chapter
        return False

def _startsvidms(el: et.Element) -> bool:
    """ Whether el starts with a \\vid milestone giving its vid: that writes the \\vid itself """
    return len(el) > 0 and el[0].tag == "ms" and el[0].get("style") == "vid" \
            and el[0].get("ref") == el.get("vid") and not (el.text or "").strip(WS)

def usx2usfm(outf: TextIO, root: Any, grammar: Optional[Grammar] = None, lastel: Any = None, version: Optional[list[int]] = None,
             escapes: str = "", forcevid: bool = False, cref: Optional[Ref] = None, book: Optional[str] = None,
             **kw: Any) -> tuple[Any, Optional[Ref]]:
    if grammar is None:
        attribmap: dict[str, str] = {}
        mcats: dict[str, str] = {}
    else:
        attribmap = grammar.attribmap
        mcats = grammar.marker_categories
    if version is None:
        vtext = root.get("version")
        if vtext:
            version = [int(x) for x in vtext.split(".")]
    if version is None:
        version = [100]
    if version < [3, 2]:
        escapes = ""
    emit = kw.get('emitter', Emitter)(outf, escapes, notilde=kw.get('notilde', False))
    paraelements = ("chapter", "para", "row", "sidebar")
    cocc = None         # the occurrence (occ) of the current verses, None for the first
    ch = None           # the running header (h) the last \\vid gave
    innote = None
    inchar = 0
    for (ev, el) in iterels(root, ("start", "end")):
        s = el.get("style", "")

        if ev == "start":
            if el.tag in paraelements and s != "":
                if lastel is not None and lastel.tail is not None:
                    emit(lastel.tail.rstrip(WS), text=True)
                # emit("\n")
            elif el.tag == "table":
                if lastel is not None and lastel.tail is not None:
                    emit(lastel.tail.rstrip(WS), text=True)
            elif lastel is not None:
                emit(lastel.tail, text=True)
            lastel = None
            prespace = False
            if el.tag == "book":
                book = el.get("code", None)
            if el.tag == "chapter":
                proc_start_ms(el, "chapter", "c", emit, "", escapes, version)
                # \c x or a typo: keep counting from the last good chapter rather than fail
                m = re.match(r"\s*(\d+)", el.get("number", "") or "")
                n = int(m.group(1)) if m else (cref.chapter if cref is not None and cref.chapter else 0)
                if cref is None:
                    cref = Ref(book=book, chapter=n, verse=0)
                else:
                    cref.chapter = n
                    cref.verse = 0
            elif el.tag == "verse":
                proc_start_ms(el, "verse", "v", emit, " ", escapes, version)
                v = el.get("number", "0")
                if cref is not None and cref.book is not None and v.isascii() and v.isdigit():
                    cref = Ref(book=cref.book, chapter=cref.chapter or 0, verse=int(v))     # quick: \v N needs no parsing
                elif cref is not None:
                    try:
                        cref = Ref(f"{cref.book or ''} {cref.chapter or 0}:{v}")
                    except (SyntaxError, ValueError):    # e.g. a backwards bridge \v 3-2
                        cref = None
                if cref is None:
                    m = re.match(r"^(\d+)(.*?)$", v)
                    if m:
                        cref = Ref(book=book, chapter=0, verse=int(m.group(1)), subverse=m.group(2) or None)
                    else:
                        cref = Ref()
            elif el.tag == "book":
                emit.tag(el)
                emit(el.get("code"))
                prespace = True
            elif el.tag in ("row", "para"):
                if emit.last not in (None, "\n"):     # e.g. after a milestone between paragraphs
                    emit("\n")
                if 'vid' in el.attrib and not _startsvidms(el):
                    r = Ref(el.get("vid", ""))
                    occ = el.get("occ", None)       # a verse given again, e.g. in a flattened module
                    h = el.get("h", None)          # the book's running header, e.g. in a flattened module
                    if version < [3, 2] and h is not None and h != ch:
                        emit(f'\\vid|ref="{r}"' + (f' occ="{occ}"' if occ is not None else "") + f' h="{h}"\\*\n')
                        ch = h
                    elif version < [3, 2] and (cref is None or forcevid or not _isnextref(cref, r, el) or occ != cocc):
                        emit(f'\\vid|ref="{r}" occ="{occ}"\\*\n' if occ is not None else f"\\vid|{r}\\*\n")
                    cref = r.last
                    cocc = occ
                if (el.text is None or not el.text.strip(WS)) and (len(el) and el[0].tag in paraelements):
                    emit.tag(el, sep="\n")
                else:
                    emit.tag(el)
            elif el.tag == "link":
                emit.tag(el)
            elif el.tag == "char":
                prefix = "+" if version == [3, 0] and inchar > 0 else ""
                emit.tag(el, prefix=prefix)
                inchar += 1
            elif el.tag in ("note", "sidebar"):
                emit.tag(el, sep="")
                if version >= [3, 2] and el.tag != "ms":
                    append_attribs(el, emit, attribmap=attribmap, init=True)
                if el.tag != "sidebar":
                    emit(" {} ".format(el.get("caller")))
                else:
                    emit("\n")
                if version < [3, 2] and "category" in el.attrib:
                    emit("\\cat {0}\\cat*".format(el.get("category")))
                innote = mcats.get(s, "") if el.tag == "note" else None
            elif el.tag == "unmatched":
                emit.tag(el, sep="")
            elif el.tag == "figure":
                if (v := el.get("file", None)) is not None:
                    del el.attrib["file"]
                    el.set("src", v)
                emit.tag(el)
            elif el.tag == "cell":
                emit.tag(el)
            elif el.tag == "optbreak":
                emit("//")
            elif el.tag == "ms":
                if s == "vid":      # an explicit \\vid sets the context, on a line of its own
                    if emit.last not in (None, "\n"):
                        emit("\n")
                    try:
                        cref = Ref(el.get("ref", ""))
                    except (SyntaxError, ValueError):
                        cref = None
                    cocc = el.get("occ", None)
                    ch = el.get("h", ch)
                emit.tag(el, sep="")
                isbare = mcats.get(s, "") != "milestone" and len(el.attrib) == 2 and el.get("x-bare", "false") == "true"
                append_attribs(el, emit, attribmap=attribmap, excludes=excludes + ["x-bare"])
                emit("\\*" if not isbare else ("" if el.tail and el.tail[0] in " \n" else " ")) # protective space
            elif el.tag == "ref":
                if el.get('gen', 'false').lower() != 'true':
                    emit("\\ref ")
            elif el.tag == "usx":
                if version is None:
                    version = el.get("version", [3,1])
                if isinstance(version, str):
                    version = [int(x.strip(WS)) for x in version.split(".")]
            elif el.tag in ("table", ):
                pass
            elif el.tag == "periph":
                name = el.get("alt", None)
                emit("\\periph" + (" "+name if name else ""))
                append_attribs(el, emit, attribmap=attribmap, excludes=["alt"])
                emit("\n")
            else:
                raise SyntaxError(el.tag)
            if version >= [3, 2] and el.tag not in ("ms", "note", "sidebar", "verse", "chapter"):
                append_attribs(el, emit, attribmap=attribmap, init=True)
            if el.text is not None and len(el.text.lstrip(WS)):
                if prespace:
                    emit(" ")
                if el.tag == "para" and s == "rem" and not len(el):     # \\rem is literal to the end of its line
                    emit(el.text.strip(WS))
                elif not(len(el)) and prespace:
                    emit(el.text.strip(WS), text=True)
                else:
                    emit(el.text.lstrip(WS), text=True)
            lastel = None
            lastopen = el

        elif ev == "end":
            if el.tag in ("para", "row", "sidebar", "book", "chapter"):
                if lastel is not None and lastel.tail is not None:
                    emit(lastel.tail.rstrip(WS), text=True)
                emit("\n")
            elif lastel is not None and lastel.tail is not None:
                emit(lastel.tail, text=True)
            if el.tag == "note":
                emit("\\{}*".format(s))
                innote = None
            elif el.tag  == "char" and (not innote or mcats.get(s, "") != innote + "char"):
                prefix = ""
                inchar = max(0, inchar - 1)
                if version <= [3, 1]:
                    append_attribs(el, emit, attribmap=attribmap)
                    if inchar > 0 and version == [3, 0]:
                        prefix = "+"
                emit("\\{}*".format(prefix+s))
            elif el.tag in ("link", "figure") and (not innote or mcats.get(s, "") != innote + "char"):
                if version <= [3, 1]:
                    append_attribs(el, emit, attribmap=attribmap)
                emit("\\{}*".format(s))
            elif el.tag == "sidebar":
                emit("\n\\{}e\n".format(s))
            elif el.tag == "ref" and el.get('gen', 'false').lower() != 'true':
                append_attribs(el, emit, attribmap=attribmap, nows=True)
                emit("\\ref*")
            elif el.tag == "book":
                emit("\n")
                if version >= [3, 1]:
                    emit("\\usfm {}\n".format(".".join([str(x) for x in version])))
            lastel = el
    return lastel, cref

