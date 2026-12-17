#!/usr/bin/env python3

from typing import Any, Callable, cast, Iterator, Optional, List, Sequence, Tuple, Union, TYPE_CHECKING
from dataclasses import dataclass
import re, json, os
from functools import reduce
from collections import UserList

if TYPE_CHECKING:
    import builtins     # str is shadowed by the str() methods in class bodies
    from typing_extensions import Self
    from usfmtc.versification import Versification

_bookslist = """GEN|50 EXO|40 LEV|27 NUM|36 DEU|34 JOS|24 JDG|21 RUT|4 1SA|31
        2SA|24 1KI|22 2KI|25 1CH|29 2CH|36 EZR|10 NEH|13 EST|10 JOB|42 PSA|150
        PRO|31 ECC|12 SNG|8 ISA|66 JER|52 LAM|5 EZK|48 DAN|12 HOS|14 JOL|3 AMO|9
        OBA|1 JON|4 MIC|7 NAM|3 HAB|3 ZEP|3 HAG|2 ZEC|14 MAL|4 ZZZ|0
        MAT|28 MRK|16 LUK|24 JHN|21 ACT|28 ROM|16 1CO|16 2CO|13 GAL|6 EPH|6 PHP|4
        COL|4 1TH|5 2TH|3 1TI|6 2TI|4 TIT|3 PHM|1 HEB|13 JAS|5 1PE|5 2PE|3 1JN|5
        2JN|1 3JN|1 JUD|1 REV|22
        TOB|14 JDT|16 ESG|10 WIS|19 SIR|51 BAR|6 LJE|1 S3Y|1 SUS|1 BEL|1 1MA|16
        2MA|15 3MA|7 4MA|18 1ES|9 2ES|16 MAN|1 PS2|1
        ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 XXA|999 XXB|999 XXC|999
        XXD|999 XXE|999 XXF|999 XXG|999 FRT|0 BAK|999 OTH|999 XXS|0 ZZZ|0 
        ZZZ|0 ZZZ|0 INT|999 CNC|999 GLO|999 TDX|999 NDX|999 DAG|14 ZZZ|0 ZZZ|0
        ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 ZZZ|0 LAO|1"""
        
_hebOrder = ["GEN", "EXO", "LEV", "NUM", "DEU", "JOS", "JDG", "1SA", "2SA", "1KI",
             "2KI", "ISA", "JER", "EZK", "HOS", "JOL", "AMO", "OBA", "JON", "MIC",
             "NAM", "HAB", "ZEP", "HAG", "ZEC", "MAL", "PSA", "PRO", "JOB", "SNG",
             "RUT", "LAM", "ECC", "EST", "DAN", "EZR", "NEH", "1CH", "2CH"]
             
_endBkCodes = {'XXG':'100', 'FRT':'A0', 'BAK':'A1', 'OTH':'A2', 'INT':'A7', 'CNC':'A8', 'GLO':'A9',
               'TDX':'B0', 'NDX':'B1', 'DAG':'B2', 'LAO':'C3', 'XXS': '101'} 

_allbooks = ["FRT", "INT", 
            "GEN", "EXO", "LEV", "NUM", "DEU", "JOS", "JDG", "RUT", "1SA", "2SA", "1KI",
            "2KI", "1CH", "2CH", "EZR", "NEH", "EST", "JOB", "PSA", "PRO", "ECC", "SNG",
            "ISA", "JER", "LAM", "EZK", "DAN", "HOS", "JOL", "AMO", "OBA", "JON", "MIC",
            "NAM", "HAB", "ZEP", "HAG", "ZEC", "MAL", 
            "TOB", "JDT", "ESG", "WIS", "SIR", "BAR", "LJE", "S3Y", "SUS", "BEL", 
            "1MA", "2MA", "3MA", "4MA", "1ES", "2ES", "MAN", "PS2", "DAG", "LAO",
            "MAT", "MRK", "LUK", "JHN", "ACT", "ROM", "1CO", "2CO", "GAL", "EPH", "PHP",
            "COL", "1TH", "2TH", "1TI", "2TI", "TIT", "PHM", "HEB", "JAS", "1PE", "2PE",
            "1JN", "2JN", "3JN", "JUD", "REV", 
            "XXA", "XXB", "XXC", "XXD", "XXE", "XXF", "XXG", "XXM", "XXS",
            "GLO", "TDX", "NDX", "CNC", "OTH", "BAK"]

nonScriptureBooks = ["FRT", "INT", "GLO", "TDX", "NDX", "CNC", "OTH", "BAK", "XXA", "XXB", "XXC", "XXD", "XXE", "XXF", "XXG", "XXM", "XXS"]

def booknum(bookcode: str) -> int:
    if len(bookcode):
        if bookcode[0] in "ABC":
            return int(bookcode[1:]) + (ord(bookcode[0])-64) * 10 + 100
        else:
            return int(bookcode)
    else:
        return 0

_allbkmap = {k: i for i, k in enumerate(_allbooks)} 

allbooks = [b.split("|")[0] for b in _bookslist.split() if b != "ZZZ|0"]
# books leaves out FRT and XXS too, so its numbers are not indexes into allbooks
_allbookindex = {b: i for i, b in enumerate(allbooks)}
books = dict((b.split("|")[0], i) for i, b in enumerate([bk for bk in _bookslist.split() if bk[-2:] != "|0"]))
bookcodes = dict((b.split("|")[0], "{:02d}".format(i+1)) for i, b in enumerate(_bookslist.split()[:99]) if b[-2:] != "|0")
bookcodes.update(_endBkCodes)
booknumbers = {k: booknum(v) for k, v in bookcodes.items()}
chaps = {b.split("|")[0]:int(b.split("|")[1]) for b in _bookslist.split()}
oneChbooks = [b.split("|")[0] for b in _bookslist.split() if b[-2:] == "|1"]


@dataclass
class _MarkerRef:
    mrkr: str
    index: Optional[int] = None
    word: Optional[int] = None
    char: Optional[str] = None

    def __eq__(self, context: object) -> bool:
        if not isinstance(context, _MarkerRef):
            return NotImplemented
        if self.mrkr != context.mrkr:
            return False
        elif self.index != context.index:
            return False
        elif self.word != context.word:
            return False
        elif self.char != context.char:
            return False
        return True

    def __str__(self) -> str:
        return self.str(force=True)

    def str(self, context: Optional['_MarkerRef']=None, force: int=0) -> str:
        res = []
        if force > 1 or context is None or context.mrkr != self.mrkr or context.index != self.index:
            res.append("!"+self.mrkr)
            if self.index is not None and self.index > 1:
                res.append("[" + str(self.index) + "]")
        if self.word is not None and (force > 1 or context is None or context.word != self.word):
            if len(res):
                res.append("!")
            res.append(str(self.word))
        if self.char is not None and (force > 1 or context is None or context.char != self.char):
            if len(res):
                res.append("+")
            res.append(str(self.char))
        return "".join([s for s in res if s is not None])

    def copy(self) -> 'Self':
        return self.__class__(self.mrkr, self.index, self.word, self.char)

    def getword(self, default: Any = 0) -> Any:
        return self.word or default

    def setword(self, val: Optional[int]) -> None:
        self.word = val

    # char is a str from parsing ("+N"), but callers set and compare it as an int
    def getchar(self, default: Any = 0) -> Any:
        return self.char or default

    def setchar(self, val: Any) -> None:
        self.char = val


def intend(s: Optional[str]) -> Optional[int]:
    if not s:
        return None
    elif s == "end":
        return -1
    return int(s)

def strend(s: int) -> str:
    if s == -1:
        return "end"
    else:
        return str(s)

def parse_wordref(s: str) -> Tuple[int, Optional[str]]:
    b = s.split("+", 1)
    word = int(b[0])
    char = "+" + b[1] if len(b) > 1 else None
    return (word, char)

def parseverse(s: str) -> Tuple[int, Optional[str]]:
    if s is None:
        return (None, None)
    m = re.match(r"^(\d+)(\S*)$", s.strip())
    if m is not None:
        return (int(m.group(1)), m.group(2))
    raise SyntaxError(f"Badly structured verse: {s}")

_reindex = re.compile(r"([0-9a-z_-]+)(?:\[([0-9]+)\])?")
def asmarkers(s: Optional[str], t: Optional[str]) -> Optional[List[_MarkerRef]]:
    res = []
    b = []
    if s is not None and len(s):
        b = s.split("!")
    if t is not None and len(t):
        b += t.split("!")
    i = 0
    while i < len(b):
        if not len(b[i]):
            i += 1
            continue
        if not (m := _reindex.match(b[i])):
            raise SyntaxError("Badly formed marker reference {} in {}".format(b, s))
        mrkr = m.group(1)
        ind = int(m.group(2)) if m.group(2) else None
        if i < len(b) - 1 and len(b[i+1]) and b[i+1][0] in "0123456789":
            word, charref = parse_wordref(b[i+1])
            i += 1
        else:
            word = None
            charref = None
        res.append(_MarkerRef(mrkr, index=ind, word=word, char=charref))
        i += 1
    return res if len(res) else None

# A book code is a letter and two letters or digits, or a digit, a letter, and a letter or digit.
# A digit is never followed by a digit, so that 23A can't be a book.
_bookre = re.compile(r"\A(?:[A-Z][A-Z0-9][A-Z0-9]|[0-9][A-Z][A-Z0-9])$")

_regexes = {
    "book": r"""(?P<transid>(?:(?:[a-z][a-z0-9_-]*)?(?:[+][a-z0-9_-]+)*|[+]){booksep})?
                    (?P<book>{bookid})
                    (?:\s+{chap})""",
    "booklax": r"""(?P<transid>(?:(?:[a-z][a-z0-9_-]*)?(?:[+][a-z0-9_-]+)*|[+]){booksep})?
                    (?P<book>(?!end){bookid})
                    (?:\s+{chap})?""",
    "afterbook": r"(?:\s+{chap})",       # after a book name matched by the environment
    "booksep": r"[:.]",                 # between a TransId (langtag+product) and the book
#    "id": r"(?:[\p{L}\p{Nl}\p{OIDS}-\p{Pat_Syn}-\p{Pat_WS}][\p{L}\p{Nl}\p{OIDS}\p{Mn}\p{Mc}\p{Nd}\p{Pc}\p{OIDC}-\p{Pat_Syn}-\p{Pat_WS}]*)",
    "id": r"(?:[a-z][a-z0-9_]*[a-z0-9]?)",
    # a leading digit has a letter and at least one more after it, so 3a is a verse, not a book
    "bookid": r"(?:[0-9][a-z][a-z0-9_]*[a-z0-9]|{id})",
    "charref": r"(?:(?:[0-9]+|end)[+]?)",
    "wordrefanon": r"",
    "mrkref": r"(?:\!{id}(?:\[[0-9]+\])?(?:\!(?:[0-9]+|end)(?:[+]{charref})?)?)",
    "wordrefonly": r"(?P<word>[0-9]+|end)(?P<char>[+]{charref})?",
    "wordref1": r"""(?:(?: \!(?P<word1>[0-9]|end)(?:[+](?P<char1>{charref}))?
                          |(?P<mrk1>{mrkref}))
                       (?P<mrkn1>{mrkref}*))""",
    "wordref2": r"""(?:(?: \!(?P<word2>[0-9]+|end)(?:[+](?P<char2>{charref}))?
                          |(?P<mrk2>{mrkref}))
                       (?P<mrkn2>{mrkref}*))""",
    "verse1": r"(?P<verse1>[0-9]+|end)(?P<subv1>[a-z]?)",
    "verse2": r"(?P<verse2>[0-9]+|end)(?P<subv2>[a-z]?)",
    "chapter": r"(?:(?P<chap>[0-9]+|end))",
    "chap": r"{chapter}(?![a-zA-Z])(?:{bidi}?[:.]{verse1})?{wordref1}?",
    "context": r"""(?:{chap}
                    | {verse2}{wordref2}? | {wordrefonly}(?P<mrkn3>{mrkref}*)
                    | (?P<char3>{charref})(?P<mrkn4>{mrkref}*))(?=[-;,\s]|$)""",
    "bidi": "[\u200E\u200F]"
    }

regexes = _regexes
for i in range(3):
    regexes = {k: v.format(**regexes) for k, v in regexes.items()}


class Environment:
    ''' Reference styling environment '''
    booksep: str = "; "
    chapsep: str = "; "
    versesep: str = ","
    cvsep: str = ":"            # after chap before verse
    bookspace: str = " "        # after the book
    rangemk: str = "-"
    sep: str = "\u200B"
    verseid: str = "v"
    end: str = "end"
    nobook: bool = False
    nochap: bool = False
    titlecase: bool = False
    __allfields__ = "booksep chapsep versesep cvsep bookspace rangemk sep verseid end nobook nochap".split()

    def __init__(self, **kw: Any) -> None:
        for k, v in kw.items():
            setattr(self, k, v)

    def localbook(self, bk: str, level: Optional[int] = -1) -> str:
        return bk.title() if self.titlecase else bk

    def localchapter(self, c: int) -> str:
        return str(c)

    def localverse(self, v: int) -> str:
        if v < 0 or v >= 200:
            return self.end
        else:
            return str(v)

    def parsebook(self, bk: str) -> str:
        if not _bookre.match(bk):
            raise SyntaxError(f"Illegal book name: {bk}")
        return bk

    def matchbook(self, s: str, start: int = 0) -> Optional[Tuple[str, int]]:
        """ Matches a local book name, which may contain spaces, at start in s.
            Returns (book id, end of the name) or None """
        return None

    def copy(self, **kw: Any) -> 'Self':
        res = self.__class__()
        for a in self.__allfields__:
            setattr(res, a, kw[a] if a in kw else getattr(self, a))
        return res

class BookNamesEnvironment(Environment):
    ''' Localising Environment based on BookNames.xml '''
    def __init__(self, *a: str, **kw: Any) -> None:
        super().__init__(**kw)
        self.booknames: dict[str, tuple[Optional[str], ...]] = {}
        self.level = 2
        self.bookstrings: dict[str, str] = {}
        if len(a):
            self.readBookNames(a[0])

    def localbook(self, bk: str, level: Optional[int] = -1) -> str:
        if level == -1:
            level = self.level
        res = self.booknames.get(bk, None)
        if res is None or level >= len(res):  # type: ignore[operator]  # a None level fails here, as before
            return super().localbook(bk, level)
        else:
            return res[level]  # type: ignore[index,return-value]  # a name missing from BookNames.xml gives None

    def parsebook(self, bk: str) -> str:
        res = self.bookstrings.get(bk.lower(), None)
        if res is None:
            return super().parsebook(bk)
        return res

    def matchbook(self, s: str, start: int = 0) -> Optional[Tuple[str, int]]:
        """ The longest book name or prefix at start, ending at a word boundary """
        longest = max((len(k) for k in self.bookstrings), default=0)
        for i in range(min(len(s), start + longest), start, -1):
            if i < len(s) and s[i].isalnum():
                continue
            res = self.bookstrings.get(s[start:i].lower(), None)
            if res is not None:
                return res, i
        return None

    def copy(self, **kw: Any) -> 'Self':
        res = super().copy(**kw)
        for a in "booknames bookstrings level".split():
            setattr(res, a, getattr(self, a))
        return res

#--- end of inherited methods

    def readBookNames(self, fpath: str) -> None:
        from xml.etree import ElementTree as et
        doc = et.parse(fpath)
        for b in doc.findall(".//book"):
            bkid = b.get("code")
            strs = [b.get(a) for a in ("abbr", "short", "long")]
            assert bkid is not None     # addBookName needs a code
            self.addBookName(bkid, *strs)

    def addBookName(self, bkid: str, *strs: Optional[str]) -> None:
        self.booknames[bkid] = strs
        self.bookstrings[bkid.lower()] = bkid
        for s in strs:
            if s is None:
                continue
            for i in range(1, len(s)):
                if s[i] == " ":
                    continue
                # first book to claim a prefix keeps it
                self.bookstrings.setdefault(s[:i+1].lower(), bkid)


class Ref:
    product: Optional[str] = None
    book: Optional[str] = None
    chapter: Optional[int] = None
    verse: Optional[int] = None
    subverse: Optional[str] = None
    word: Optional[int] = None
    char: Optional[int] = None
    mrkrs: Optional[List["_MarkerRef"]] = None
    strend: int     # index in the parsed string after the reference
    strict: bool
    env: Optional[Environment]

    # "Loading" while the versification is being read, which itself makes references
    versification: Optional[Union["Versification", str]] = None
    _rebook = re.compile(regexes["book"], flags=re.X|re.I)
    _rebooklax = re.compile(regexes["booklax"], flags=re.X|re.I)
    _reafterbook = re.compile(regexes["afterbook"], flags=re.X|re.I)
    _reafterbooklax = re.compile(regexes["afterbook"] + "?", flags=re.X|re.I)
    _recontext = re.compile(regexes["context"], flags=re.X)
    _parmlist = ('product', 'book', 'chapter', 'verse', 'subverse', 'word', 'char', 'mrkrs')

    def __new__(cls, string: Optional[str] = None,
                    context: Optional['Ref'] = None, start: int = -1,
                    bookranges: bool = False, **kw: Any) -> Any:
        # Any: a string can give a RefRange rather than a Ref
        if string is None or not len(string) or start != -1:
            return super().__new__(cls)
        res = RefList(string, context=context, bookranges=bookranges, **kw)
        res.simplify(bookranges=bookranges)
        if len(res) == 0:
            raise SyntaxError(f"Empty reference: '{string}'")
        elif len(res) != 1:
            raise SyntaxError(f"Non contiguous ranges in reference: '{string}'")
        if res[0].__class__ != cls and not isinstance(res[0], RefRange):
            return res[0].copy(cls=cls)
        return res[0]

    @classmethod
    def fromBCV(cls, bcv: int) -> Optional["Ref"]:
        """ Parses an int BBBCCCVVV into a reference """
        v = bcv % 1000
        b = int(bcv / 1000000)
        c = int((bcv - b * 1000000) / 1000)
        try:
            bk = allbooks[b-1]
        except IndexError:
            return None
        return cls(book=bk, chapter=c, verse=v)

    @classmethod
    def loadversification(cls, fname: Optional[str]=None) -> Optional[Union["Versification", str]]:
        from usfmtc.versification import cached_versification
        if fname is None:
            fname = os.path.join(os.path.dirname(__file__), 'org.vrs')
        cls.versification = "Loading"
        cls.versification = cached_versification(fname)
        return cls.versification

    def __init__(self, s: Optional[str]=None,
                    context: Optional['Ref']=None, start:int=0, strict: bool=False, fullmatch: bool=False, **kw: Any) -> None:
        if getattr(self, 'chapter', None) is not None or getattr(self, 'book', None) is not None:
            return
        self.strict = strict
        self.env = kw.get('env', None)
        if s is not None:
            if fullmatch and not len(s):
                raise SyntaxError(f"Empty reference string")
            self.parse(s, context=(context.last if context is not None else None), start=start, strict=strict, **kw)
            if self.strend < len(s) and fullmatch:
                raise SyntaxError(f"Extra content after reference {s[0:self.strend]} | {s[self.strend:]}")
        elif context is not None:
            hitlimit = False
            for a in self._parmlist:
                v = kw.get(a, None)
                if v is not None:
                    hitlimit = True
                elif not hitlimit:
                    v = getattr(context.last, a, None)
                    if a == 'product' and v == "":      # what follows a +: has no product
                        v = None
                setattr(self, a, v)
            if not hasattr(self, 'strend'):
                self.strend = context.strend
        else:
            for a in self._parmlist:
                v = kw.get(a, None)
                if a == "verse" and v is not None and not isinstance(v, int):
                    (v, subverse) = parseverse(v)
                    if subverse and kw.get('subverse', None) is None:
                        kw['subverse'] = subverse
                setattr(self, a, v)
            if not hasattr(self, 'strend'):
                self.strend = 0
        if 'versification' in kw:
            self.versification = kw['versification']

    def parse(self, s: str, context: Optional['Ref']=None, start: int=0, strict: bool=False, single: bool=True, **kw: Any) -> None:
        """ Parses a single scripture reference relative to context if given.
            start is an index into the string
            strict requires at least a book and chapter
            single sets chapter to 1 for single chapter books"""
        self.strend = start
        if s is None or not len(s):
            return 
        p: dict[str, Any] = {}
        while start < len(s) and s[start].isspace():
            start += 1
        bookre = self._rebook if strict else self._rebooklax
        # an environment can match local book names, which may hold spaces
        envbook = self.env.matchbook(s, start) if self.env is not None else None
        if envbook is not None and (m := (self._reafterbook if strict else self._reafterbooklax).match(s, envbook[1])):
            p['product'] = None
            p['book'] = envbook[0]
            start = envbook[1]      # the rest is matched from the end of the name
        elif m := bookre.match(s, start):
            # without the final booksep. A +: is no product, rather than the context's
            p['product'] = m.group('transid')[:-1].lstrip('+') if m.group('transid') else None
            p['book'] = self.parsebook(m.group('book'), strict=strict)
        elif not (m:= self._recontext.match(s, start)):
            raise SyntaxError("Cannot parse reference '{}' ({})".format(s[start:], s))
        gs = m.groupdict()
        p['chapter'] = intend(gs.get('chap', None))
        # an unmatched group is there as None, so the alternatives are taken with or
        p['verse'] = intend(gs.get('verse1') or gs.get('verse2'))
        p['subverse'] = gs.get('subv1') or gs.get('subv2') or None
        p['word'] = intend(gs.get('word1') or gs.get('word2') or gs.get('word'))
        p['char'] = intend(gs.get('char') or gs.get('char1') or gs.get('char2'))
        mnum = "2" if 'mrk2' in gs else "1"
        p['mrkrs'] = asmarkers(gs.get('mrk'+mnum, None), gs.get('mrkn'+mnum, None))
        if 'book' not in p and context is not None and p['chapter'] is not None and p['verse'] is None and p['word'] is None:
            rep = None
            if context.char is not None:
                rep = 'char'
            elif context.word is not None:
                rep = 'word'
            elif context.verse is not None:
                rep = 'verse'
            if rep is not None:
                p[rep] = p['chapter']
                p['chapter'] = None 
        self.strend = m.end(0)
        if p.get('mrkrs', None) == []:
            p['mrkrs'] = None
        if single and p.get('book', None) in oneChbooks and p['verse'] is None:
            p['verse'] = p['chapter']
            p['chapter'] = 1
        self.__init__(None, context, strict=strict, **p)  # type: ignore[misc]   # fills in self

    def parsebook(self, bk: str, strict:bool=True) -> str:
        if self.env is not None:
            return self.env.parsebook(bk)
        bk = bk.upper()     # be kind
        if strict > 0 and not _bookre.match(bk) or len(bk) > 3:
            raise SyntaxError(f"Illegal book name: {bk}")
        return bk

    def __str__(self) -> str:
        return self.str()

    def __repr__(self) -> str:
        return "Ref('"+self.str(force=2)+"')"

    def __eq__(self, o: object) -> bool:
        if not isinstance(o, Ref):
            return False
        res = all(getattr(self, a) is None or getattr(o, a) is None or getattr(self, a) == getattr(o, a) for a in self._parmlist)
        # res = all(getattr(self, a) == getattr(o, a) for a in self._parmlist)
        return res

    def identical(self, o: object) -> bool:
        """ Tests to see if two references are identical """
        if not isinstance(o, Ref):
            return False
        for a in self._parmlist:
            if getattr(self, a) != getattr(o, a):
                return False
        return True

    def __contains__(self, o: 'Ref | RefRange | None') -> bool:
        """ self is a point and is inside or equal to o """
        if o is None:
            return False
        if isinstance(o, RefRange):
            end = self.end()
            return o.first >= self and o.last <= end
        if self.book != o.book:
            return False
        return all(getattr(self, a) is None or getattr(self, a) == getattr(o, a) for a in self._parmlist)

    def __lt__(self, o: 'Ref | RefRange | None') -> bool:
        """ self entirely precedes o """
        if o is None:
            return False
        elif not isinstance(o, Ref):
            return o > self
        if self.book != o.book:
            return books.get(self.book or "", 200) < books.get(o.book or "", 200)
        elif self.chapter is None or o.chapter is None:
            return False
        elif self.chapter != o.chapter:
            return (self.chapter or 0) < (o.chapter or 0)
        elif self.verse is None or o.verse is None:
            return False
        elif self.verse != o.verse:
            if self.verse == -1:
                return False
            elif o.verse == -1:
                return True
            return (self.verse or 0) < (o.verse or 0)
        elif self.subverse != o.subverse:
            if self.subverse is None:
                return True
            elif o.subverse is None:
                return False
            else:
                return self.subverse < o.subverse
        elif self.word != o.word:
            if self.word is None:
                return False        # a full verse does not preceded a word in the verse
            return (self.word or 0) < (o.word or 0)
        elif self.char != o.char:
            if self.char is None:
                return False
            return (self.char or 0) < (o.char or 0)
        return False

    def __gt__(self, o: 'Ref | RefRange | None') -> bool:
        """ self comes entirely after o """
        if o is None:
            return True
        return not self <= o

    def __le__(self, o: 'Ref | RefRange') -> bool:
        """ self finishes before o finishes """
        return self < o or self in o

    def __ge__(self, o: 'Ref | RefRange') -> bool:
        """ self starts after o starts """
        return self > o or self in o

    def __hash__(self) -> int:
        return hash(tuple(getattr(self, a, "") for a in self._parmlist))

    def __iter__(self) -> Iterator['Ref']:
        # RefRangeIter has no __iter__, but iter() only needs __next__
        return RefRangeIter(self)  # type: ignore[return-value]

    def str(self, context: Optional['Ref'] = None, force: int = 0, env: Optional['Environment'] = None,
            level: Optional[int] = -1, start:str = "book", fullchap:bool = False) -> str:
        def neqa(c: Any, s: Any, a: str) -> bool:
            if getattr(s, a, None) is None:
                return False
            if getattr(c, a, None) is None:
                return True
            return getattr(c, a) != getattr(s, a) or a == start
        if env is None:
            env = getattr(self, 'env', None)
        iniforce = force
        if context is None:
            context = Ref()
        else:
            context = context.last
        res = []
        sep = ''
        if (env is None or not env.nobook) and getattr(self, 'product', None) is not None \
                and (self.product != (getattr(context, 'product', None) or "") or start == 'product'):
            res.append(self.product or '+')  # +: if going back to no product
            res.append(':')
            force = max(2, iniforce)        # a product is followed by a full reference
        if (env is None or not env.nobook) and (force > 1 or neqa(context, self, 'book')):
            res.append(env.localbook(getattr(self, 'book', ""), level=level) if env else getattr(self, 'book', ""))
            sep = env.bookspace if env else ' '
            force = max(2, iniforce)
        oneChap = getattr(self, 'book', '') in oneChbooks and not fullchap
        nskipchap = any(getattr(self, a, None) is not None for a in ('chapter', 'verse', 'word'))
        if (env is None or not env.nochap) and not oneChap and nskipchap and (force > 1 or neqa(context, self, 'chapter')):
            if len(res):
                res.append(sep)
            res.append(env.localchapter(getattr(self, 'chapter', 0)) if env else str(getattr(self, 'chapter', 0)))
            sep = env.cvsep if env else ':'
            start = "verse"
        if getattr(self, 'verse', None) is not None and (force > 1 or neqa(context, self, 'verse')
                                                          or neqa(context, self, 'subverse')):
            if len(res):
                res.append(sep)
            elif start == "verse" and env:
                res.append(env.verseid)
            res.append(env.localverse(getattr(self, 'verse', 0)) if env else strend(getattr(self, 'verse', 0)))
            res.append(getattr(self, 'subverse', '') or "")
            force = max(2, iniforce)
        sep = "!"
        if self.word is not None and (force > 1 or context.word is not None and neqa(context, self, 'word')):
            if len(res):
                res.append(sep)
            res.append(strend(self.word))
            if self.word != 0:
                force = max(2, iniforce)
            else:
                force = iniforce
        else:
            force = iniforce
        sep = "+"
        if self.char is not None and (force > 1 or context.char is not None and neqa(context, self, 'char')):
            if len(res):
                res.append(sep)
            res.append(strend(self.char))
            force = max(2, iniforce)
        else:
            force = iniforce
        sep = "!"
        if self.mrkrs is not None and len(self.mrkrs):
            for i, m in enumerate(self.mrkrs):
                if force < 2 and context is not None and context.mrkrs is not None and i < len(context.mrkrs):
                    if context.mrkrs[i] != m:
                        res.append(m.str(context=context.mrkrs[i], force=force or (len(res) != 0)))
                else:       # nothing in the context to leave it out against
                    res.append(m.str(force=force))
        return "".join([s for s in res if s is not None])

    def bcv(self) -> int:
        """ Returns an integer BBBCCCVVV """
        if self.book is None or self.chapter is None or self.verse is None:
            raise ValueError(f"{self!r} needs a book, chapter and verse to give a BBBCCCVVV")
        return ((_allbookindex[self.book] + 1) * 1000 + self.chapter) * 1000 + self.verse

    @property
    def first(self) -> "Ref":
        return self

    @property
    def last(self) -> "Ref":
        return self

    def copy(self, cls: Optional[type['Ref']] = None, **kws: Any) -> 'Ref':
        if cls is None:
            cls = self.__class__
        if not kws:
            # the common case, done directly: what __init__ would give for these values
            res: Ref = cls.__new__(cls)
            res.strict = False
            res.env = None
            for a in self._parmlist:
                setattr(res, a, getattr(self, a))
            if res.mrkrs is not None:
                res.mrkrs = [m.copy() for m in res.mrkrs]
            res.strend = 0
            res.versification = self.versification
            return res
        kw = {k: getattr(self, k) for k in self._parmlist}
        if kw.get('mrkrs', None) is not None:
            kw['mrkrs'] = [m.copy() for m in kw['mrkrs']]
        kw['versification'] = self.versification
        kw.update(kws)
        return cls(**kw)

    def _setall(self, val: int, stopat: Optional['builtins.str'] = None) -> 'Ref':
        res = self.copy()
        for a in ('chapter', 'verse', 'word', 'char'):
            if getattr(self, a, None) is None:
                setattr(res, a, val)
            if a == stopat:
                break
        return res

    def _vrs(self) -> Optional["Versification"]:
        """ The versification, the default if none is set. None while it is being read """
        vrs = self.first.versification or Ref.loadversification()
        return None if isinstance(vrs, str) else vrs

    def end(self, verseonly: bool = True) -> 'Ref':
        ''' Returns the last reference in the given reference. verseonly limits
            the result to the verse, otherwise goes to character '''
        res = self._setall(-1, stopat="verse" if verseonly else None)
        if res.chapter == -1:
            vrs = self._vrs()
            vbk = vrs[self.book] if vrs is not None else None
            if vbk is not None:
                res.chapter = len(vbk) - 1      # vbk[0] precedes chapter 1
        if res.verse == -1:
            res.verse = self._getmaxvrs(self.book, res.chapter)
        return res

    def start(self, verseonly: bool = True) -> 'Ref':
        ''' Returns the first reference in the reference. verseonly limits
            the result to the verse, otherwise goes to the chapter '''
        return self._setall(1, stopat="verse" if verseonly else None)

    def expand(self, verseonly: bool = True) -> 'Ref | RefRange':
        ''' Returns a RefRange of the first and last in the reference '''
        return RefRange(self.start(verseonly=verseonly), self.end(verseonly=verseonly))

    def _getmaxvrs(self, bk: Optional['builtins.str'], chap: Optional[int]) -> int:
        """ Returns the maximum verse for the book and chapter in this versification """
        if chap is None:
            return 200
        vrs = self._vrs()
        if vrs is None:
            return 200
        vbk = vrs[bk]
        if vbk is None:
            return 200
        if len(vbk) <= chap:
            maxvrs = -1
        else:
            maxvrs = vbk[chap] - (vbk[chap-1] if chap > 1 else 0)
        return maxvrs

    def isvalid(self) -> bool:
        """ Returns whether the reference is valid in its versification """
        vrs = self._vrs()
        if self.book not in books:
            return False
        elif vrs is None:
            return True     # can't tell while the versification is read
        book = vrs[self.book]
        if book is None:
            return False
        elif self.chapter is None:      # a whole book
            return True
        elif len(book) <= self.chapter:
            return False
        elif self.verse is None:        # a whole chapter
            return True
        elif book[self.chapter] - book[self.chapter-1] < self.verse:
            return False
        # checking subverse, word and char involves having access to the document
        return True

    def nextverse(self, after: bool = False, thisbook: bool = False) -> Optional['Ref']:
        """ Returns the reference following this. If after is set then return
            the reference after the known value (e.g. "GEN" returns "EXO 1:1")
            otherwise return the first ref in reference (GEN 1:1). thisbook
            being set means not to return a reference outside this book. """
        r = self.first.copy()
        r.subverse = None
        maxvrs = self._getmaxvrs(r.book, r.chapter)
        if r.verse is None:
            r.verse = maxvrs + 1 if after else 1
        else:
            r.verse += 1
        if r.verse > maxvrs:
            vrs = self._vrs()
            if vrs is None:
                maxchap = 200
            else:
                maxchap = len(vrs[r.book] or [])
            r.chapter = (r.chapter + 1) if r.chapter is not None else maxchap+1 if after else 1
            r.verse = 1
            if r.book not in books:
                r.book = "GEN"
                r.chapter = 1
            elif not thisbook and (vrs is None or r.chapter >= len(vrs[r.book] or [])):
                newbk = _allbookindex[r.book] + 1
                while newbk < len(allbooks) and allbooks[newbk] not in books:
                    newbk += 1
                if newbk >= len(allbooks):
                    return None
                r.book = allbooks[newbk]
                r.chapter = 1
        return r

    def allchaps(self) -> Iterator['Ref']:
        """ Yields each chapter in the reference """
        if self.chapter is not None:
            yield self
            return
        endchap = self.end().chapter
        assert endchap is not None
        for c in range(1, endchap + 1):
            yield Ref(product=self.product, book=self.book, chapter=c)

    def allbooks(self) -> Iterator['Ref']:
        yield self

    def getword(self, default: Any = 0) -> Any:
        if self.mrkrs is not None and len(self.mrkrs):
            return self.mrkrs[-1].word or default
        else:
            return self.word or default

    def setword(self, val: Optional[int]) -> None:
        if self.mrkrs is not None and len(self.mrkrs):
            self.mrkrs[-1].word = val
        else:
            self.word = val

    def getchar(self, default: Any = 0) -> Any:
        if self.mrkrs is not None and len(self.mrkrs):
            return self.mrkrs[-1].char or default
        else:
            return self.char or default

    def setchar(self, val: Any) -> None:
        if self.mrkrs is not None and len(self.mrkrs):
            self.mrkrs[-1].char = val
        else:
            self.char = val


class RefRange:
    first: Ref
    last: Ref
    versification: Optional[Union["Versification", str]]     # set by Versification.remap
    strict: bool
    strend: int
    sep: str

    @classmethod
    def fromRef(cls, r: Ref) -> 'Ref | RefRange':
        return cls(r, r.end())

    def __new__(cls, first: Ref, last: Ref, **kw: Any) -> Any:
        # Any: identical ends give the Ref, not a RefRange
        if first.identical(last):
            return first
        return super().__new__(cls)

    def __init__(self, first: Ref, last: Ref, strict: bool=False, test: bool=True,  **kw: Any) -> None:
        self.strict = strict
        self.first = first.first
        self.last = last.last
        self.strend = first.strend + 1 + last.strend
        if 'sep' in kw:
            self.sep = kw['sep']
        if getattr(self.last, 'book', None) is None:
            self.last.book = self.first.book
        if test and self.last < self.first:
            raise ValueError(f"{first=} is after {last=}")
        if isinstance(self.first, RefRange):
            raise ValueError(f"Nested RefRange({self.first})")
        if isinstance(self.last, RefRange):
            raise ValueError(f"Nested RefRange({self.last})")

    def __getattr__(self, a: str) -> Any:
        if a in Ref._parmlist:
            f = getattr(self.first, a)
            l = getattr(self.last, a)
            if not self.__dict__.get("strict", False) or f == l:
                return f
            else:
                raise AttributeError(f"RefRange unequal values for {a}. {f} != {l}")
        raise AttributeError(f"RefRange unknown attribute {a}")

    def str(self, context:Optional[Ref]=None, **kw: Any) -> str:
        res = [self.first.str(context, **kw)]
        res.append(getattr(self, 'sep', "-"))
        kw['start'] = ''
        res.append(self.last.str(self.first, **kw))
        return "".join(res)

    def __str__(self) -> 'builtins.str':
        return self.str()

    def __repr__(self) -> 'builtins.str':
        return "RefRange({!r}-{!r})".format(self.first, self.last)

    def __eq__(self, other: object) -> bool:
        """ The ranges are identical """
        if not isinstance(other, RefRange):
            return False
        return self.first == other.first and self.last == other.last

    def __lt__(self, o: 'Ref | RefRange') -> bool:
        """ We are entirely before the start of the other """
        return self.last < o.first

    def __le__(self, o: 'Ref | RefRange') -> bool:
        """ None of us is after the other """
        return not self.last > o.last

    def __gt__(self, o: 'Ref | RefRange') -> bool:
        """ We are entirely after the last of the other """
        return self.first > o.last

    def __ge__(self, o: 'Ref | RefRange') -> bool:
        """ None of us is before the start of the other """
        return not self.last < o.first

    def __hash__(self) -> int:
        return hash((self.first, self.last))

    def __contains__(self, r: 'Ref | RefRange') -> bool:
        """ Tests for entire containment of r inside self """
        return r.first >= self.first and r.last <= self.last

    def expand(self) -> 'Self':
        self.first = self.first.start()
        self.last = self.last.end()
        return self

    def isvalid(self) -> bool:
        return self.first.isvalid() and self.last.isvalid()

    def __iter__(self) -> Iterator[Ref]:
        # RefRangeIter has no __iter__, but iter() only needs __next__
        return RefRangeIter(self)  # type: ignore[return-value]

    def __next__(self) -> Iterator[Ref]:
        r: Optional[Ref] = self.first
        while r is not None and r <= self.last:
            yield r
            r = r.nextverse()

    def allchaps(self) -> Iterator['Ref | RefRange']:
        """ Yields each chapter in the range: whole chapters as chapter refs,
            partial ones as ranges or verses """
        if self.first.book != self.last.book:
            for r in self.expandBooks():
                yield from r.allchaps()
            return
        first, last = self.first.start(), self.last.end()
        bk = first.book
        assert first.chapter is not None and last.chapter is not None   # start() and end() set them
        for c in range(first.chapter, last.chapter + 1):
            maxvrs = first._getmaxvrs(bk, c)
            s = first if c == first.chapter else Ref(product=first.product, book=bk, chapter=c, verse=1)
            e = last if c == last.chapter else Ref(product=first.product, book=bk, chapter=c, verse=maxvrs)
            if s.verse == 1 and e.verse == maxvrs and s.subverse is None and e.subverse is None:
                yield Ref(product=first.product, book=bk, chapter=c)
            else:
                yield RefRange(s, e)

    def allbooks(self) -> Iterator['Ref | RefRange']:
        """ Yields each book in the range: whole books as book refs """
        if self.first.book != self.last.book:
            for r in self.expandBooks():
                yield from r.allbooks()
            return
        first, last = self.first.start(), self.last.end()
        end = Ref(book=first.book).end()
        if (first.chapter, first.verse, first.subverse) == (1, 1, None) \
                and (last.chapter, last.verse, last.subverse) == (end.chapter, end.verse, None):
            yield Ref(product=first.product, book=first.book)
        else:
            yield RefRange(first, last)

    def copy(self, cls: Optional[type] = None) -> 'Ref | RefRange':
        if cls is None or not issubclass(cls, RefRange):
            cls = self.__class__
        return cls(self.first, self.last)

    def expandBooks(self) -> List['Ref | RefRange']:
        ''' Return a list of Refs and RefRanges such that no result spans more
            than one book '''
        def nextbook(bk: 'builtins.str') -> Optional['builtins.str']:
            try:
                return allbooks[_allbookindex[bk]+1]
            except (IndexError, KeyError):
                return None

        book = self.first.book
        if book is None:
            return [self]
        product = self.first.product        # each book's part is in the same product
        res: List[Ref | RefRange] = [self.__class__(self.first, self.first.__class__(product=product, book=book, chapter=chaps[book], verse=-1))]
        book = nextbook(book)
        while book is not None and book != self.last.book:
            res.append(self.first.__class__(product=product, book=book))
            book = nextbook(book)
        res.append(self.__class__(self.first.__class__(product=product, book=book, chapter=1, verse=1), self.last))
        return res


class RefRangeIter:

    def __init__(self, base: 'Ref | RefRange') -> None:
        self.r: Optional[Ref] = base.first.start()
        self.last = base.last.end()

    def __next__(self) -> Ref:
        if self.r is None:
            raise StopIteration
        res = self.r
        nxt = self.r.nextverse() if self.r < self.last else None
        self.r = nxt if nxt is not None and nxt <= self.last else None     # don't go past the end
        return res


_rerangesep = re.compile("\\s*[\u200F\u200E]?-[\u200F\u200E]?\\s*")    # the - in a range

class RefList(UserList[Union[Ref, "RefRange"]]):
    def __init__(self, content: Optional[str | Sequence[Ref | RefRange] | Ref | RefRange] = None,
                context: Optional[Ref]=None, start: int=0, sep: Optional[str]=None, 
                strict: bool=False, **kw: Any) -> None:
        if issubclass(content.__class__, (list, tuple, RefList)):
            super().__init__(content)
        elif issubclass(content.__class__, (Ref, RefRange)):
            super().__init__([content])
        else:
            super().__init__()
            if content is not None and len(content):        # assume it's a str
                self.parse(cast(str, content), context, start=start, sep=sep, strict=strict, **kw)
        self.strict = strict

    def parse(self, s: str, context: Optional[Ref]=None, start:int=0, sep: Optional[str]=None, bookranges:bool=False,
                            factory: Callable[..., Any] = Ref, rangefactory: Callable[..., Any] = RefRange, **kw: Any) -> None:
        res: List[Ref | RefRange] = []
        if sep is None or all(x in "\n\t\r ,;" for x in sep):
            sep = "\n\r\t ,;"
        start = 0
        lastr = context
        inrange = False
        while start < len(s):
            if s[start] in sep:
                start += 1
                continue
            if (m := _rerangesep.match(s, start)):
                rangesep = m.group(0).strip()
                if not len(res) or issubclass(res[-1].__class__, RefRange): # or res[-1].chapter is None:
                    raise SyntaxError(f"Bad - in {s} ({s[start:]})")
                inrange = True
                start += len(rangesep)
                continue
            r = factory(s, context=lastr, start=start, fullmatch=False, **kw)
            if not bookranges and r.first.book != r.last.book:
                res.extend(r.expandBooks())
            if inrange:
                rr = rangefactory(res[-1], r, sep=rangesep, **kw) if rangesep != "-" else rangefactory(res[-1], r, **kw)
                res[-1] = rr
                if not bookranges and rr.first.book != rr.last.book:
                    res[-1:] = rr.expandBooks()
                inrange = False
            else:
                res.append(r)
            lastr = r
            start = r.strend
        self.extend(res)

    def __str__(self) -> str:
        return self.str()

    def str(self, context: Optional[Ref] = None, force: int = 0, env: Optional['Environment'] = None, nosep: bool = True, **kw: Any) -> str:
        res = []
        for i, r in enumerate(self):
            if (not nosep or i > 0) and context is not None:
                if context.last.book == r.first.book and context.last.chapter == r.first.chapter:
                    res.append(",")
                else:
                    res.append("; ")
            res.append(r.str(context, force=force, env=env, **kw))
            context = r.last
            kw['start'] = ""
        return "".join(res)

    def __getattr__(self, a: 'builtins.str') -> Any:
        if self.__dict__.get("strict", False):
            raise AttributeError(f"Ref attribute {a} queried on strict list")
        if 'data' in self.__dict__ and len(self) and a in Ref._parmlist:
            return getattr(self[0], a)
        raise AttributeError(f"Bad attribute {a} or missing references")

    def simplify(self, sort: bool = True, bookranges: bool = False) -> 'Self':
        if len(self) == 1 and isinstance(self[0], Ref) and self[0].book is not None \
                and any(getattr(self[0], a) is not None for a in Ref._parmlist[3:]):
            return self     # a lone reference to a point below the chapter is already simple
        res: List[Ref | RefRange] = []
        lastref: Ref | RefRange = Ref()
        temp: List[Ref | RefRange] = []
        if sort:
            self.sort()
        for i,r in enumerate(self):
            t: Optional[Ref]
            t, u = (r.first, r.last)
            if r.first == r.last and all(getattr(r.first, a, None) is None for a in Ref._parmlist[3:]):
                if isinstance(r, RefRange):
                    r.last = Ref(product=r.first.product, book=r.first.book, chapter=r.first.chapter)
                else:
                    r = self[i] = RefRange(r.first, Ref(product=r.first.product, book=r.first.book, chapter=r.first.chapter))
            n = lastref.last.nextverse(after=True, thisbook = not bookranges)
            if t in lastref:
                t = n
            if t > u:
                continue
            if t == n and lastref.last.book is not None:
                temp = []
                if isinstance(res[-1], RefRange):
                    res[-1].last = u
                else:
                    res[-1] = RefRange(res[-1], u)
            else:
                if len(temp):
                    res.extend(temp)
                    temp = []
                if r.first.book != r.last.book:
                    rs = self.bookrange(r)
                    res.extend(rs)
                else:
                    res.append(r)
            lastref = r
        self[:] = res
        return self

    @property
    def first(self) -> Optional[Ref]:
        return self[0].first if len(self) else None

    @property
    def last(self) -> Optional[Ref]:
        return self[-1].last if len(self) else None

    def allrefs(self) -> Iterator[Ref]:
        for r in self:
            yield from r

    def allchaps(self) -> Iterator[Ref | RefRange]:
        for r in self:
            yield from r.allchaps()

    def allbooks(self) -> Iterator[Ref | RefRange]:
        for r in self:
            yield from r.allbooks()

    def bookrange(self, r: Ref | RefRange) -> List[Ref | RefRange]:
        def wholebook(x: Ref) -> Ref:
            res: Ref = x.copy(chapter=None, verse=None, subverse=None, word=None, char=None, mrkrs=None)
            return res
        res: List[Ref | RefRange] = []
        if r.first.chapter not in (None, 1) or r.first.verse not in (None, 1):
            res.append(RefRange(r.first, wholebook(r.first).end()))
        else:       # from the start of the book
            res.append(wholebook(r.first))
        if r.last.chapter is not None or r.last.verse is not None:
            res.append(RefRange(wholebook(r.last).start(), r.last))
        else:
            res.append(r.last)
        try:
            first = allbooks.index(r.first.book)  # type: ignore[arg-type]  # a None book raises ValueError, handled below
            last = allbooks.index(r.last.book)  # type: ignore[arg-type]
        except ValueError:
            return res
        for i in range(first+1, last):
            res.insert(-1, Ref(allbooks[i]))
        return res

class RefJSONEncoder(json.JSONEncoder):
    def default(self, obj: Any) -> Any:
        if isinstance(obj, (Ref, RefRange, RefList)):
            return str(obj)
        elif isinstance(obj, set):
            return sorted(obj)
        return super().default(obj)


def main() -> None:
    import sys

    if len(sys.argv) > 1:
        s = " ".join(sys.argv[1:])
        res = RefList(s)
        print(res.str(force=1))

if __name__ == "__main__":
    main()
