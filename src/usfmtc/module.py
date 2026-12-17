""" Paratext module flattener.

A module is a USFM document containing \\m... milestones and $ expressions.
The Module class walks a parsed module document and expands its contents
into plain USFM/USX. flattenModuleFile reads and flattens a module file in
one call. To read a module yourself, use readFile(..., preprocess=protect),
which keeps the backslashes in quoted arguments and $# comments from the USFM
parser.
"""

import re, inspect, io, os
from typing import Any, Callable, cast, Iterable, Iterator, Literal, Mapping, Optional, Dict, List, Set, Tuple, TypeVar, Union, TYPE_CHECKING
from usfmtc.reference import RefList, Ref, RefRange, Environment
from usfmtc.usfmgenerate import usx2usfm
if TYPE_CHECKING:
    from typing_extensions import Self      # typing.Self is 3.11+; only the type checker reads this
    from usfmtc.projects import Project, Projects
    from usfmtc.versification import Versification

_F = TypeVar("_F", bound=Callable[..., Any])


class ModuleError(Exception):
    """ An error in a module """


def note(err: Exception, context: Optional[str] = None, line: Optional[int] = None) -> Exception:
    """ Adds where in the module err happened, as it passes out through the
        flattener: context as a note (innermost first), and the module line as
        err.moduleline if not yet known. Re-raise err itself (bare raise) so that
        its traceback is kept. Returns err. """
    if context:
        if hasattr(err, "add_note"):
            err.add_note(context)
        else:                       # before Python 3.11
            setattr(err, "__notes__", getattr(err, "__notes__", []) + [context])
    if getattr(err, "moduleline", None) is None:
        setattr(err, "moduleline", line)
    return err


def errormessage(err: Exception) -> str:
    """ The message of an exception from flattening, followed by where it happened """
    return "; ".join([str(err)] + list(getattr(err, "__notes__", [])))


class Line(int):
    """ A line number in a module file. file names the included file it is in,
        relative to the module, or is None for the module itself """
    file: Optional[str]

    def __new__(cls, n: int, file: Optional[str] = None) -> "Self":
        res = super().__new__(cls, n)
        res.file = file
        return res

    def __str__(self) -> str:
        return f"{self.file}:{int(self)}" if self.file else str(int(self))

    def __format__(self, spec: str) -> str:
        return format(str(self), spec) if not spec else super().__format__(spec)

    @classmethod
    def at(cls, pos: Any, offset: int = 0) -> Optional["Line"]:
        """ The line of a parser position, or None """
        if pos is None or pos.l < 0:
            return None
        return cls(pos.l + 1 + offset, pos.kw.get("file", None))


class Result:
    """ A node in a parsed expression: literal text or a quoted literal """
    TEXT, QUOTED, CALL, VAR = range(4)

    def __init__(self, s: str, kind: int = TEXT, src: Optional[str] = None, at: Optional[int] = None) -> None:
        self.s = s
        self.kind = kind
        self.src = src          # source text, where it differs from s
        self.at = at            # offset of the source in the expanded string
        self.namenodes: Optional[List["Result"]] = None   # for ${...}, the nodes giving the name

    def __repr__(self) -> str:
        return f"Result({self.s!r}, {self.kind})"

    def istext(self) -> bool:
        return self.kind == self.TEXT

    def isliteral(self) -> bool:
        """ Text that is output as is, quoted or not """
        return self.kind in (self.TEXT, self.QUOTED)

    def iscall(self) -> bool:
        return self.kind == self.CALL

    def isvar(self) -> bool:
        return self.kind == self.VAR

    def isempty(self) -> bool:
        return self.istext() and not self.s

    def lstrip(self) -> "Result":
        """ Whitespace around unquoted text is insignificant """
        return Result(self.s.lstrip()) if self.istext() else self

    def rstrip(self) -> "Result":
        return Result(self.s.rstrip()) if self.istext() else self


class _Call(Result):
    """ A $name(...) function call. Each argument is a list of nodes. """
    def __init__(self, name: str, args: List[List[Result]], start: int, src: str) -> None:
        super().__init__(name, self.CALL, src, start)
        self.name = name
        self.args = args

    def __repr__(self) -> str:
        return f"Call({self.name}, {self.args!r})"


def modulefn(name: str, lazy: bool = False) -> Callable[[_F], _F]:
    """ Registers a method as the implementation of the module function $name.
        A lazy function is passed its arguments as functions that evaluate them. """
    def deco(fn: _F) -> _F:
        setattr(fn, "_modulefn", name)
        setattr(fn, "_modulelazy", lazy)
        return fn
    return deco


def modulems(name: str, end: Optional[str] = None, middle: Optional[str] = None) -> Callable[[_F], _F]:
    """ Registers a method as the handler of the module milestone \\name. It is
        passed the milestone element, whose attributes are not yet expanded. If
        end is given, \\name..\\end is a block and the element holds its contents.
        A middle milestone in the block is gathered as a block to the end. """
    def deco(fn: _F) -> _F:
        setattr(fn, "_modulems", name)
        setattr(fn, "_modulemsend", end)
        setattr(fn, "_modulemsmiddle", middle)
        return fn
    return deco


_callre = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*|\{[^}\n]*\})\(")

def protect(src: str) -> str:
    """ Doubles the backslashes in quoted arguments of $ calls and in $# comments
        of module source, so that the USFM parser, which reads \\\\ as \\, gives
        them back as written rather than as markers. A quote starts a literal
        only at the start of an argument, as in Module._parse. Any $name( is
        taken as a call, since macros are not known yet. """
    res = []
    i = 0
    depth = 0           # open parentheses in calls
    argstart = False    # at the start of an argument
    while i < len(src):
        c = src[i]
        if depth and argstart and c in "\"'":
            j = src.find(c, i + 1)
            if j < 0:                       # unterminated: _parse reports it
                res.append(src[i:])
                break
            res.append(c + src[i+1:j].replace("\\", "\\\\") + c)
            i = j + 1
            argstart = False
        elif src.startswith("$$", i):
            res.append("$$")
            i += 2
        elif src.startswith("$#", i):
            j = src.find("\n", i)
            j = len(src) if j < 0 else j
            res.append(src[i:j].replace("\\", "\\\\"))
            i = j
        elif c == "$" and (m := _callre.match(src, i)):
            res.append(m.group(0))
            i = m.end()
            depth += 1
            argstart = True
        else:
            res.append(c)
            i += 1
            if depth:
                if c == "(":
                    depth += 1
                elif c == ")":
                    depth -= 1
                argstart = (c == ",") or (argstart and c.isspace())
    return "".join(res)


moduleext = os.path.join(os.path.dirname(__file__), "modules.ext")      # the module markers

def _parseerrors(doc: Any) -> List[Tuple[str, Optional[Line]]]:
    """ The errors the USFM parser found in doc, as (message, line) """
    return [(err[0], Line.at(err[1] if len(err) > 1 else None)) for err in (doc.errors or [])]


def flattenModuleFile(fname: str, project: Union["Project", str, None] = None,
                      projects: Union["Projects", str, List[str], Tuple[str, ...], None] = None,
                      booknames: Optional[str] = None,
                      moderrors: Optional[List[Any]] = None, **kw: Any) -> Any:
    """ Reads a module file (any format readFile knows) and flattens it, returning
        the flattened USX document. USFM is protected (see protect) before it is
        parsed, and the module markers (moduleext) are added to the grammar.
        The keyword arguments go to both readFile (e.g. informat, grammar,
        extfiles, strict) and Module() (e.g. lang, variables, envs), and each
        takes what it knows. In addition:
        project:    the Project to flatten the module in, or its name in projects.
        projects:   a Projects, or a directory (or list of them) of projects, to find
                    project and the projects of reference products. Defaults to the
                    current directory if project is a name.
        booknames:  a BookNames.xml for the module language, instead of the project's.
        moderrors:  a list to which (message, line) is added for each error the USFM
                    parser found in the module and the files it includes.
        Raises ValueError if the file can't be read or the project isn't found.
        Flattening stops at the first error, which is raised as is, with where in
        the module it happened added (see note and errormessage). """
    from usfmtc.usfm import readFile
    from usfmtc.projects import Projects
    from usfmtc.reference import BookNamesEnvironment
    envs = dict(kw.pop("envs", None) or {})
    kw["extfiles"] = [moduleext] + list(kw.get("extfiles", None) or [])
    doc = readFile(fname, preprocess=protect, **kw)
    if doc is None:
        raise ValueError(f"Can't read {fname}")
    if projects is None and isinstance(project, str):
        projects = os.getcwd()
    if isinstance(projects, str):
        projects = [projects]
    if isinstance(projects, (list, tuple)):
        projects = Projects(*projects)
    if isinstance(project, str):
        assert projects is not None     # set from the current directory above
        name, project = project, projects.findProject(project)
        if project is None:
            raise ValueError(f"No project {name} in {', '.join(projects.treedirs)}")
    envs.setdefault("*", Environment())
    if booknames is not None:
        lang = kw.get("lang", None) or (project.lang if project is not None else "*")
        envs[lang] = BookNamesEnvironment(booknames)
    mod = Module(doc, envs=envs, project=project, projects=projects, path=fname, **kw)
    try:
        return mod.flatten()
    finally:
        if moderrors is not None:
            moderrors.extend(_parseerrors(doc) + mod.errors)


class Module:
    """ Flattens a parsed module document.

        doc is a USX object as read by usfmtc. envs maps language tags to reference
        Environments (e.g. BookNamesEnvironment) used to localise references;
        the "*" entry is the fallback. lang is the default language. variables
        gives initial global variables: name -> value, where a value is a string
        (its "*" form) or a dict of language tag -> string.

        Flattening stops at the first error, raising it with where in the module
        it happened added (see note). errors holds the USFM parser's errors in
        included files, as (message, module line or None). """

    _protect = "\ufdd0"       # stands for a backslash of plain text while output is parsed
    listsep = "\x1c"
    pairsep = "\x1e"       # between key and value in a dict item
    _blocktags = ("book", "para", "chapter", "table", "row", "sidebar")
    _holdertags = ("usx", "ms", "sidebar")     # elements whose children are blocks
    _namere = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
    _nonamere = re.compile(r"(?=\()")       # the empty name of $(...)
    maxdepth = 50               # macro call nesting limit

    def __init__(self, doc: Any, envs: Optional[Dict[str, Environment]] = None, lang: Optional[str] = None,
                 variables: Optional[Dict[str, Union[str, Dict[str, str]]]] = None,
                 project: Optional["Project"] = None, projects: Optional["Projects"] = None,
                 path: Optional[str] = None,
                 ldmldir: Optional[str] = None, refreshldml: bool = False,
                 ldmlfetch: Optional[Callable[[str], bytes]] = None,
                 hlevel: Optional[int] = 1, **kw: Any) -> None:
        """ project is the Project (see ptsettings) the module is flattened in: it gives
            the default language and its book names, and the scripture for references
            without a product. projects (a Projects) finds the projects of products.
            path is the module's file, which \\minclude names are relative to.
            hlevel is the level of book name (0 abbr, 1 short as in \\toc2, 2 long) that
            each passage's \\vid gives as its running header (h), from the books of the
            project the scripture comes from; None gives none.
            ldmldir holds the flattened LDML files for $ldml (default the user's
            cache), refreshldml says to fetch them again, with ldmlfetch (see
            ldml.getFlatLdml).
            Other keyword arguments are ignored, so that one bundle of options can
            be given to readFile and Module (see flattenModuleFile). """
        self.doc = doc
        self.hlevel = hlevel
        self.envs = dict(envs or {})
        self.project = project
        self.projects = projects
        if project is not None:
            assert project.lang is not None     # ParatextSettings.parse() always sets langid
            self.lang = lang or project.lang
            self.envs.setdefault(project.lang, project.refenv)
            self.envs.setdefault("*", Environment())
        else:
            self.lang = lang or "*"
        self.frames: List[Dict[str, Dict[str, str]]] = [{}]          # variable frames, global first: name -> {lang: value}
        for k, v in (variables or {}).items():
            self.frames[0][k] = dict(v) if isinstance(v, dict) else {"*": v}
        if self.lang != "*":
            self.frames[0].setdefault("LANG", {"*": self.lang})
        self.errors: List[Tuple[str, Optional[int]]] = []
        self.functions: Dict[str, Callable[..., str]] = {}
        self.milestones: Dict[str, Callable[..., Any]] = {}
        self.blocks: Dict[str, str] = {}            # start milestone -> end milestone
        self.middles: Dict[str, str] = {}           # start milestone -> middle milestone
        self.macros: Dict[str, Tuple[List[str], Optional[str], Any]] = {}  # name -> (params, rest param or None, body)
        self.refconfigs: Dict[str, Dict[str, Any]] = {"default": dict(self._refsettings)}     # \mrefconfig name -> settings
        self.verseoccs: Dict[Tuple[Optional[str], Optional[int], str], int] = {}         # (book, chapter, verse) -> the last occurrence \mref gave it
        self.topdefs: Set[Any] = set()        # top level \\mdef-s elements, removed by the walk
        self.depth = 0
        self.path = path
        self.ldmlopts: Dict[str, Any] = {"ldmldir": ldmldir, "refresh": refreshldml, "fetch": ldmlfetch}
        self.ldmls: Dict[str, Any] = {}             # lang -> LDML tree, got once per flattening
        self.locs: List[Tuple[Any, str]] = []              # (Pos, string) being expanded, innermost last
        for k in dir(self.__class__):
            v = getattr(self.__class__, k)
            if not callable(v):
                continue
            if hasattr(v, "_modulefn"):
                self.functions[v._modulefn] = getattr(self, k)
            if hasattr(v, "_modulems"):
                self.milestones[v._modulems] = getattr(self, k)
                if v._modulemsend is not None:
                    self.blocks[v._modulems] = v._modulemsend
                if v._modulemsmiddle is not None:
                    self.middles[v._modulems] = v._modulemsmiddle

    def flatten(self) -> Any:
        """ Returns a copy of the document with its contents expanded """
        res = self.doc.copy(deep=True)
        self._includes(res.getroot(), self.path, [os.path.abspath(self.path)] if self.path else [])
        self._gather(res.getroot())
        self._macros(res.getroot())
        self._walk(res.getroot())
        return res

    def _includes(self, root: Any, path: Optional[str], stack: List[str]) -> None:
        """ Replaces each \\minclude milestone in root with the contents of the
            module file it names, relative to path, with its own includes done.
            stack holds the files being included. """
        for e in [e for e in root.iter("ms") if e.get("style", None) == "minclude"]:
            try:
                rep = self._include(e, path, stack)
            except Exception as err:
                note(err, "in \\minclude", self._lineof(e))
                raise
            self._splice(e.parent, e, [rep])

    def _include(self, e: Any, path: Optional[str], stack: List[str]) -> Any:
        """ The root of the module file that \\minclude e names, without its \\id """
        from usfmtc.usfm import readFile
        name = self._attr(e, "name").strip()
        if not name:
            raise ModuleError("\\minclude has no name")
        fpath = os.path.abspath(os.path.join(os.path.dirname(path) if path else "", name))
        if fpath in stack:
            raise ModuleError(f"{name} includes itself")
        if not os.path.exists(fpath):
            raise ModuleError(f"No file {name} to include")
        doc = readFile(fpath, preprocess=protect, grammar=self.doc.grammar)
        if doc is None:
            raise ModuleError(f"Can't read {name}")
        rel = os.path.relpath(fpath, os.path.dirname(stack[0])) if len(stack) else name
        root = doc.getroot()
        for c in root.iter():           # so errors in it say where they are
            for a in ("pos", "textpos", "tailpos"):
                p = getattr(c, a, None)
                if p is not None:
                    p.kw["file"] = rel
        for err in (doc.errors or []):
            if len(err) > 1 and err[1] is not None:
                err[1].kw["file"] = rel
        self.errors.extend(_parseerrors(doc))
        for c in list(root):
            if c.tag == "book":
                root.remove(c)
        self._includes(root, fpath, stack + [fpath])
        return root

    def _gather(self, root: Any) -> None:
        """ Turns each block milestone pair into a single start milestone element
            holding the block's contents. Inner blocks are gathered first. """
        ends = set(self.blocks.values())
        middles = set(self.middles.values())
        stack: List[List[Any]] = []          # [start, middle or None]
        pairs: List[Tuple[Any, ...]] = []
        given = set(root.iter())
        empties = {e for e in given if self._isempty(e)}
        for e in root.iter("ms"):
            s = e.get("style", None)
            if s in self.blocks:
                stack.append([e, None])
            elif s in ends:
                if stack and self.blocks[stack[-1][0].get("style")] == s:
                    pairs.append((*stack.pop(), e))
                else:
                    raise note(ModuleError(f"Unexpected \\{s}"), line=self._lineof(e))
            elif s in middles:
                if stack and stack[-1][1] is None and self.middles.get(stack[-1][0].get("style")) == s:
                    stack[-1][1] = e
                else:
                    raise note(ModuleError(f"Unexpected \\{s}"), line=self._lineof(e))
        for e, m in stack:
            raise note(ModuleError(f"Missing \\{self.blocks[e.get('style')]}"), line=self._lineof(e))
        for s, m, e in pairs:
            self._gatherblock(root, s, e)
            if m is not None:       # the middle holds the rest of the block
                last = e.__class__("ms", {}, parent=s)
                s.append(last)
                self._gatherblock(s, m, last)
        self._prune(root, given, empties)

    @staticmethod
    def _isempty(e: Any) -> bool:
        return not len(e) and not (e.text and e.text.strip())

    def _prune(self, root: Any, given: Set[Any], empties: Set[Any]) -> None:
        """ Removes the elements that gathering left empty, and then any of their
            parents left empty, but not milestones. Of the elements given, those
            that were empty are kept, as are those with attributes (other than
            style). Elements that gathering made, by splitting, have only copied
            attributes and go. """
        def isgone(e: Any) -> bool:
            if e.tag == "ms" or not self._isempty(e) or e in empties:
                return False
            return e not in given or not (set(e.keys()) - {"style"})
        while True:
            parents = {c: p for p in root.iter() for c in p}
            gone = [e for e in parents if isgone(e)]
            if not gone:
                return
            for e in gone:
                self._replace(parents[e], e, "")

    def _macros(self, root: Any) -> None:
        """ Enters each top level \\mdef-s block of the gathered document into the
            macro table. The walk removes them and reports those inside blocks. """
        parents = {c: p for p in root.iter() for c in p}
        for e in list(root.iter("ms")):
            if e.get("style", None) != "mdef-s":
                continue
            p = parents[e]
            a = p
            while a.tag != "ms" and a in parents:
                a = parents[a]
            if a.tag == "ms":
                continue
            self.topdefs.add(e)
            try:
                self._defmacro(e)
            except Exception as err:
                note(err, "in \\mdef-s", self._lineof(e))
                raise

    def _defmacro(self, e: Any) -> None:
        name = self._attr(e, "name").strip()
        if not self._namere.fullmatch(name):
            raise ModuleError(f"Bad macro name {name!r}")
        if name in self.macros or name in self.functions:
            raise ModuleError(f"${name} is already defined")
        params = [a.strip() for a in self._attr(e, "args").split(",")]
        params = [a for a in params if a]
        rest = None
        if params and params[-1].endswith(("…", "...")):
            rest = params.pop().rstrip(".…").strip()
        for a in params + ([rest] if rest is not None else []):
            if not self._namere.fullmatch(a):
                raise ModuleError(f"Bad parameter name {a!r} in ${name}")
        self.macros[name] = (params, rest, e)

    def _callmacro(self, name: str, args: List[str], line: Optional[int] = None) -> str:
        """ Runs a macro in a new frame holding its parameters, chained to global,
            returning its expanded contents as USFM text """
        params, rest, body = self.macros[name]
        if len(args) < len(params) or (rest is None and len(args) > len(params)):
            raise ModuleError(f"Wrong number of arguments ({len(args)}) to ${name}")
        bindings = dict(zip(params, args))
        if rest is not None:
            bindings[rest] = self._list(args[len(params):])
        if self.depth >= self.maxdepth:
            raise ModuleError(f"Macro calls nested more than {self.maxdepth} deep in ${name}")
        self.depth += 1
        try:
            return self._usfm(self._runblock(body, bindings, chain=False)).strip()
        except Exception as err:
            note(err, f"in macro ${name}" + (f" called at line {line}" if line else ""))
            raise
        finally:
            self.depth -= 1

    @staticmethod
    def _gatherblock(root: Any, start: Any, end: Any) -> None:
        """ Moves everything between start and end into start, removing end. Elements
            the block cuts across are split, and the part following end joins the
            element holding start, as if the block's text were not there. """
        parents = {c: p for p in root.iter() for c in p}
        def pos(e: Any, which: str) -> Any:
            return getattr(e, which + "pos", None)
        def move(e: Any, parent: Any, i: Optional[int] = None) -> None:
            parents[e].remove(e)
            if i is None:
                parent.append(e)
            else:
                parent.insert(i, e)
            parents[e] = e.parent = parent
        def split(e: Any, after: bool) -> Any:
            """ Moves e (or what follows e if after) and later siblings into a copy
                of e's parent inserted after it. Returns the copy. """
            p = parents[e]
            res = p.copy(children=False)
            res.text, res.tail, p.tail = None, p.tail, None
            res.tailpos = pos(p, "tail")
            if after:
                res.text, e.tail = e.tail, None
                res.textpos = pos(e, "tail")
            kids = list(p)
            for c in kids[kids.index(e) + (1 if after else 0):]:
                move(c, res)
            pp = parents[p]
            pp.insert(list(pp).index(p) + 1, res)
            parents[res] = res.parent = pp
            return res
        sancs = [start]
        while sancs[-1] in parents:
            sancs.append(parents[sancs[-1]])
        top = end
        while top not in sancs:
            top = parents[top]
        # top is the common ancestor. Split the end side so that what follows end
        # is in a separate element, and the start side so that start leads its
        # own element, at each level below top.
        endtext = endpos = None
        etop = end
        after = None
        while parents[etop] is not top:
            after = split(etop, True)
            etop = parents[etop]
        if after is None:
            endtext, end.tail = end.tail, None
            endpos = pos(end, "tail")
        stop = start
        while parents[stop] is not top:
            stop = split(stop, False)
        head = None
        if stop is not start:
            head = top[list(top).index(stop) - 1]
            for c in list(stop)[1:]:
                move(c, start)
        start.text, start.tail = start.tail, None
        start.textpos = pos(start, "tail")
        kids = list(top)
        body = kids[kids.index(stop)+1:kids.index(etop)+1]
        for c in body:
            move(c, start)
        parents[end].remove(end)
        if stop is not start:
            top.remove(stop)
            move(start, head)
        # what followed end continues the element holding start
        if after is not None and head is not None:
            start.tail, start.tailpos = after.text, pos(after, "text")
            for c in list(after):
                move(c, head)
            head.tail, head.tailpos = after.tail, pos(after, "tail")
            top.remove(after)
        else:
            start.tail, start.tailpos = endtext, endpos

    def _walk(self, e: Any) -> None:
        """ Expands e and its contents in document order. Module milestones are
            executed and removed. """
        for k, v in e.attrib.items():
            pos = getattr(e, "pos", None) or getattr(e, "textpos", None)  # attributes are on one line
            e.set(k, self.expand(v, pos, f"in {k} of \\{e.get('style', e.tag)}"))
        self._walkcontent(e)

    def _walkcontent(self, e: Any) -> None:
        kids = list(e)      # what output adds is final, so is not walked
        if e.text:
            text, frag = self._output(e.text, getattr(e, "textpos", None) or getattr(e, "pos", None))
            e.text = text if frag is None else None
            if frag is not None:
                e = self._place(e, None, text, frag)
        for c in kids:
            fn = self.milestones.get(c.get("style", None), None) if c.tag == "ms" else None
            if fn is None:
                self._walk(c)
                rep = None
            else:
                try:
                    rep = fn(c) or ""
                except Exception as err:
                    line = self._lineof(c)
                    at = f" at line {line}" if line is not None and getattr(err, "moduleline", None) not in (None, line) else ""
                    note(err, f"in \\{c.get('style')}{at}", line)
                    raise
            frag = None
            if c.tail:
                text, frag = self._output(c.tail, getattr(c, "tailpos", None))
                c.tail = text if frag is None else None
                if frag is not None:    # a placeholder keeps the tail's place
                    ph = c.__class__("ms", {}, parent=e)
                    e.insert(list(e).index(c) + 1, ph)
            if isinstance(rep, list):
                e = self._splice(e, c, rep)     # later siblings may have moved
            elif rep is not None:
                self._replace(e, c, rep)
            if frag is not None:
                e = self._place(e, ph, text, frag)

    def _output(self, s: str, pos: Any) -> Tuple[str, Any]:
        """ Expands content text. Returns the text and, if values in it hold USFM
            markup, the text parsed as a fragment (see _fragment), else None. """
        parts = self._expandparts(s, pos)
        text = "".join(t for t, v in parts)
        if not any(v and "\\" in t for t, v in parts):
            return text, None
        return text, self._fragment(parts)

    def _place(self, parent: Any, ph: Any, text: str, frag: Any) -> Any:
        """ Puts the parsed text frag in parent in place of the placeholder ph, or
            as its text if ph is None. Returns the element now holding what
            followed. """
        if ph is None:
            ph = frag.__class__("ms", {}, parent=parent)
            parent.insert(0, ph)
        try:
            return self._splice(parent, ph, [frag])
        except Exception as err:
            note(err, "in output text", self._lineof(parent))
            raise

    def _fragment(self, parts: List[Tuple[str, bool]]) -> Any:
        """ Parses the (text, is value) parts as USFM. Only values are markup.
            Returns an element holding the leading inline content then any blocks. """
        from usfmtc.usfm import readFile
        s = "".join(t if v else t.replace("\\", self._protect) for t, v in parts)
        try:
            doc = readFile("\\id GEN\n\\p " + s, informat="usfm",
                           grammar=getattr(self.doc, "grammar", None))
        except Exception as err:
            note(err, f"in parsing output {self._brief(s)!r}")
            raise
        if doc is None:
            raise ModuleError(f"Can't parse output {self._brief(s)!r}")
        root = doc.getroot()
        kids = [c for c in root if c.tag != "book"]
        res = root.__class__("usx", {})
        lead = kids.pop(0)
        res.text = lead.text
        for c in list(lead) + kids:
            res.append(c)
            c.parent = res
        for e in res.iter():
            for k, v in e.attrib.items():
                e.set(k, v.replace(self._protect, "\\"))
            if e.text:
                e.text = e.text.replace(self._protect, "\\")
            if e.tail:
                e.tail = e.tail.replace(self._protect, "\\")
        # whitespace at the ends belongs to the context, whatever the parser kept
        lws = s[:len(s) - len(s.lstrip())]
        tws = s[len(s.rstrip()):]
        res.text = lws + (res.text or "").lstrip()
        last = res[-1] if len(res) and res[-1].tag in self._blocktags else res
        if last.tag in ("usx", "para"):
            if len(last):
                last[-1].tail = (last[-1].tail or "").rstrip() + tws
            else:
                last.text = (last.text or "").rstrip() + tws
        return res

    @staticmethod
    def _replace(parent: Any, e: Any, s: str) -> None:
        """ Replaces element e with the text s """
        s += e.tail or ""
        i = list(parent).index(e)
        if i > 0:
            prev = parent[i-1]
            prev.tail = (prev.tail or "") + s
        else:
            parent.text = (parent.text or "") + s
        parent.remove(e)

    @classmethod
    def _splice(cls, parent: Any, e: Any, containers: List[Any]) -> Any:
        """ Replaces block element e in parent with the contents of the expanded
            containers, as if their USFM text stood in place of e: inline content
            continues the current paragraph and block level content starts a new
            one. Unless parent holds blocks, the blocks become its siblings and what
            followed e continues the last of them. Returns the element now holding
            what followed e. """
        class Cursor:
            """ An insertion point: the end of what precedes index i in el """
            def __init__(self, el: Any, i: int) -> None:
                self.el, self.i = el, i
            def text(self, s: Optional[str]) -> None:
                if not s:
                    return
                if self.i > 0:
                    prev = self.el[self.i-1]
                    prev.tail = (prev.tail or "") + s
                else:
                    self.el.text = (self.el.text or "") + s
            def add(self, c: Any) -> None:
                self.el.insert(self.i, c)
                c.parent = self.el
                self.i += 1
        hasblocks = any(cls._isblock(c) for b in containers for c in b)
        split = hasblocks and parent.tag not in cls._holdertags
        if split and (parent.tag not in cls._blocktags or parent.parent is None):
            raise ModuleError(f"No room for paragraphs in \\{parent.get('style', parent.tag)}")
        i = list(parent).index(e)
        parent.remove(e)
        if not split:
            following = None
            inline = blocks = Cursor(parent, i)
        else:
            following = list(parent)[i:]
            for c in following:
                parent.remove(c)
            inline = Cursor(parent, i)
            pp = parent.parent
            blocks = Cursor(pp, list(pp).index(parent) + 1)
        for b in containers:
            inline.text(b.text)
            for c in list(b):
                b.remove(c)
                tail, c.tail = c.tail, None
                if cls._isblock(c):
                    blocks.add(c)
                    if c.tag != "ms":       # a \\vid holds nothing
                        inline = Cursor(c, len(c))
                else:
                    inline.add(c)
                inline.text(tail)
        inline.text(e.tail)
        if following is None:
            return parent
        for c in following:
            inline.add(c)
        return inline.el

    def expand(self, s: str, pos: Any = None, where: Optional[str] = None) -> str:
        """ Expands a content string, which starts at pos in the module. If an
            expansion fails, where is the outermost context added to the error. """
        return "".join(t for t, v in self._expandparts(s, pos, where))

    def _expandparts(self, s: str, pos: Any = None, where: Optional[str] = None) -> List[Tuple[str, bool]]:
        """ Expands as for expand, returning (text, is a value) parts """
        res: List[Tuple[str, bool]] = []
        self.locs.append((pos, s))
        try:
            for n in self._parse(s, 0, "")[0]:
                if n.isliteral():
                    res.append((n.s, False))
                    continue
                try:
                    v = self._eval(n)
                    if self.listsep in v or self.pairsep in v:
                        assert n.src is not None    # a variable or call node has its source
                        raise note(ModuleError("A list can't be output, use $join()"),
                                     f"in {self._brief(n.src)}")
                    res.append((v, True))
                except Exception as err:
                    note(err, where, self._line(n.at))
                    raise
        finally:
            self.locs.pop()
        return res

    def evaluate(self, s: str, pos: Any = None) -> str:
        """ Expands a string, which starts at pos in the module """
        res: List[str] = []
        self.locs.append((pos, s))
        try:
            for n in self._parse(s, 0, "")[0]:
                res.append(self._eval(n))
        finally:
            self.locs.pop()
        return "".join(res)

    def _attr(self, e: Any, name: str) -> str:
        """ Evaluates attribute name of the milestone e """
        v = e.get(name, "")
        try:
            return self.evaluate(v, getattr(e, "pos", None))
        except Exception as err:
            note(err, f'in {name}="{self._brief(v)}"')
            raise

    def _line(self, at: Optional[int] = None) -> Optional[int]:
        """ The module line of offset at in the string being expanded """
        if not self.locs or self.locs[-1][0] is None:
            return None
        pos, s = self.locs[-1]
        return Line.at(pos, s.count("\n", 0, at) if at else 0)

    @staticmethod
    def _lineof(e: Any) -> Optional[int]:
        return Line.at(getattr(e, "pos", None))

    @staticmethod
    def _brief(s: str, n: int = 40) -> str:
        """ s in brief, for error messages """
        s = " ".join(s.split())
        return s if len(s) <= n else s[:n-1] + "…"

    def _eval(self, n: Result) -> str:
        if n.isliteral():
            return n.s
        if n.isvar():
            if n.namenodes is not None:
                try:
                    return self.getvar(self._name(n.namenodes))
                except Exception as err:
                    note(err, f"in {self._brief(n.src or n.s)}", self._line(n.at))
                    raise
            if self._findvar(n.s) is None:
                return n.src or n.s         # not a variable, so literal
            return self.getvar(n.s)
        assert isinstance(n, _Call)
        name = n.name
        try:
            if n.namenodes is not None:
                name = self._name(n.namenodes)
                if name not in self.functions and name not in self.macros:
                    raise ModuleError(f"No function or macro ${name}")
            if name in self.macros:     # a macro's arguments are always strings
                return self._callmacro(name, ["".join(self._eval(x) for x in a) for a in n.args],
                                       self._line(n.at))
            fn = self.functions.get(name, None)
            if fn is None:
                raise ModuleError(f"No function or macro ${name}")
            args: List[Any]
            if getattr(fn, "_modulelazy", False):
                args = [lambda a=a: "".join(self._eval(x) for x in a) for a in n.args]
            else:
                args = ["".join(self._eval(x) for x in a) for a in n.args]
            try:
                inspect.signature(fn).bind(*args)
            except TypeError:
                raise ModuleError(f"Wrong number of arguments ({len(args)}) to ${name}")
            return fn(*args)
        except Exception as err:
            # the innermost call is shown in full, the calls around it by name.
            # A macro call says where it is itself.
            if name in self.macros:
                ctx = None
            elif getattr(err, "__notes__", None):
                ctx = f"in ${name}"
            else:
                ctx = f"in {self._brief(n.src or n.s)}"
            note(err, ctx, self._line(n.at))
            raise

    def _name(self, nodes: List[Result]) -> str:
        """ Evaluates the contents of ${...} as a name """
        name = "".join(self._eval(x) for x in nodes).strip()
        if not self._namere.fullmatch(name):
            raise ModuleError(f"Bad name {name!r}")
        return name

    def _parse(self, s: str, i: int, stops: str) -> Tuple[List[Result], int]:
        """ Parses s from i until an unquoted character in stops (or the end).
            Returns (nodes, index of the stop character). """
        nodes: List[Result] = []
        text: List[str] = []
        def flush() -> None:
            if text:
                nodes.append(Result("".join(text)))
                text.clear()
        while i < len(s):
            c = s[i]
            if c in stops:
                break
            if c in "\"'" and stops and not nodes and not "".join(text).strip():
                # quoted literal at the start of an argument
                j = s.find(c, i+1)
                if j < 0:
                    raise ModuleError(f"Unterminated quote in {s}")
                text.clear()
                nodes.append(Result(s[i+1:j], Result.QUOTED))
                i = j + 1
                continue
            if c != "$":
                text.append(c)
                i += 1
                continue
            nxt = s[i+1:i+2]
            if nxt == "$":
                text.append("$")
                i += 2
            elif s.startswith("${}", i):
                i += 3
            elif nxt == "{" and (m := self._namere.match(s, i+2)) and s[m.end():m.end()+1] == "}":
                flush()
                nodes.append(Result(m.group(0), Result.VAR, s[i:m.end()+1], i))
                i = m.end() + 1
            elif nxt == "{":                    # ${...} computes a name
                inner, j = self._parse(s, i+2, "}")
                if j >= len(s):                 # no }, so literal
                    text.append("$")
                    i += 1
                    continue
                flush()
                node: Result
                if s[j+1:j+2] == "(":
                    node, i = self._parsecall(s, s[i+1:j+1], i, j+2)
                else:
                    node, i = Result(s[i:j+1], Result.VAR, s[i:j+1], i), j+1
                node.namenodes = inner
                nodes.append(node)
            elif nxt == "#":
                j = s.find("\n", i)
                i = len(s) if j < 0 else j
            elif (m := self._namere.match(s, i+1) or self._nonamere.match(s, i+1)):
                flush()                         # $(...) is a call with no name
                if (m.group(0) in self.functions or m.group(0) in self.macros) \
                        and s[m.end():m.end()+1] == "(":
                    call, i = self._parsecall(s, m.group(0), i, m.end() + 1)
                    nodes.append(call)
                else:
                    nodes.append(Result(m.group(0), Result.VAR, s[i:m.end()], i))
                    i = m.end()
            else:                               # unrecognised $ is literal
                text.append("$")
                i += 1
        flush()
        return nodes, i

    def _parsecall(self, s: str, name: str, start: int, i: int) -> Tuple[_Call, int]:
        """ Parses the argument list of a call; i is just after the '('. """
        args: List[List[Result]] = []
        if (m := re.compile(r"\s*\)").match(s, i)):
            return _Call(name, args, start, s[start:m.end()]), m.end()
        while True:
            arg, i = self._parse(s, i, ",)")
            args.append(self._stripws(arg))
            if i >= len(s):
                raise ModuleError(f"Missing ) in call to ${name}")
            i += 1
            if s[i-1] == ")":
                return _Call(name, args, start, s[start:i]), i

    @staticmethod
    def _stripws(arg: List[Result]) -> List[Result]:
        """ Whitespace around an argument is insignificant """
        if arg:
            arg[0] = arg[0].lstrip()
            arg[-1] = arg[-1].rstrip()
        return [a for a in arg if not a.isempty()]

    def _findvar(self, name: str) -> Optional[Dict[str, str]]:
        """ Returns the forms of the innermost binding of name, or None """
        for f in reversed(self.frames):
            if name in f:
                return f[name]
        return None

    def getvar(self, name: str, lang: str = "*", default: Optional[str] = None) -> str:
        """ Reads a variable: the frame chain chooses the variable, then lang chooses
            its form: exact tag, else "*", else default """
        forms = self._findvar(name)
        if forms is not None:
            for k in (lang, "*"):
                if k in forms:
                    return forms[k]
        if default is None:
            raise ModuleError(f"No value for ${name}" + (f" in {lang}" if lang != "*" else ""))
        return default

    def _runblock(self, e: Any, bindings: Optional[Mapping[str, Union[str, Dict[str, str]]]] = None,
                  chain: bool = True) -> Any:
        """ Returns an expanded copy of the contents of block e, leaving e unchanged.
            Blocks run in the current frame. Given bindings (a macro call), the
            expansion runs in a new frame holding them, chained to the current
            frames, or if not chain, only to global. """
        res = e.copy(deep=True)
        res.tail = None
        saved = self.frames
        if bindings is not None:
            frame = {k: dict(v) if isinstance(v, dict) else {"*": v} for k, v in bindings.items()}
            self.frames = (saved if chain else saved[:1]) + [frame]
        try:
            self._walkcontent(res)
        finally:
            self.frames = saved
        return res

    def _usfm(self, e: Any) -> str:
        """ Returns the contents of e as USFM text """
        root = e.__class__("usx", {"version": "3.1"})
        # inline content before any block goes in an unmarked para, which ends the line
        lead = e.__class__("para", {"style": ""})
        lead.text = e.text
        root.append(lead)
        for c in list(e):
            if len(root) > 1 or self._isblock(c):
                root.append(c)
            else:
                lead.append(c)
        res = io.StringIO()
        usx2usfm(res, root, grammar=getattr(self.doc, "grammar", None))
        return re.sub(r"\s*\n\s*", "\n", res.getvalue())    # line breaks are just spaces

    def setvar(self, name: str, value: str, lang: str = "*") -> None:
        """ Writes a variable. If the name is bound in a non-global frame, the write
            goes to the innermost frame, else to global. """
        if any(name in f for f in self.frames[1:]):
            frame = self.frames[-1]
        else:
            frame = self.frames[0]
        frame.setdefault(name, {})[lang] = value

    def _lang(self, lang: Optional[str]) -> str:
        """ The language lang, else $LANG, else the module's language """
        return (lang or "").strip() or self.getvar("LANG", "*", "").strip() or self.lang

    def _env(self, lang: Optional[str]) -> Environment:
        """ The reference environment for the language (see _lang), falling back
            to the "*" environment """
        lang = self._lang(lang)
        env = self.envs.get(lang, self.envs.get("*", None))
        if env is None:
            raise ModuleError(f"No reference environment for language {lang}")
        return env

    def _project(self, product: Optional[str]) -> "Project":
        """ The project to take a reference's scripture from: the module's project,
            or the one for the reference's product, e.g. en+BSB """
        if not product:
            if self.project is None:
                raise ModuleError("No project to take scripture from")
            return self.project
        res = self.projects.find(product) if self.projects is not None else None
        if res is None:
            raise ModuleError(f"No project for {product}")
        return res

    def _vrs(self) -> "Versification":
        """ The module's versification, named by $VRS: a bundled name or a .vrs
            file, relative to the module's file. Without it, the versification
            of the module's project, else eng. """
        from usfmtc.versification import cached_versification
        name = self.getvar("VRS", "*", "").strip()
        if not name and self.project is not None:
            res = self.project.settings.getVersification()
            if res is not None:
                return res
        name = name or "eng"
        if self.path is not None and os.path.exists(os.path.join(os.path.dirname(self.path), name)):
            name = os.path.join(os.path.dirname(self.path), name)
        res = cached_versification(name)
        if res is None:
            raise ModuleError(f"Unknown versification {name}")
        return res

    def _torefs(self, r: Union[Ref, RefRange], project: "Project") -> Tuple[Any, Union[Ref, RefRange], Optional["Versification"]]:
        """ The scripture for ref r, in $VRS, in project: its doc and r in the
            project's versification, and that versification if it differs """
        doc = project.books.getusx(r.first.book)
        if doc is None:
            raise ModuleError(f"No {r.first.book} in project {project.prjid}")
        vrs = self._vrs()
        pvrs = project.settings.getVersification()
        if pvrs is None or pvrs is vrs or vrs.issame_map(pvrs):
            return doc, r, None
        if isinstance(r, Ref) and r.verse is not None:
            return doc, vrs.remap(r, pvrs), pvrs
        return doc, vrs.remap(RefRange(r.first.start(), r.last.end()), pvrs), pvrs

    @staticmethod
    def _cat(doc: Any, e: Any) -> str:
        """ The marker category of paragraph e in doc, else "" """
        if e.tag != "para" or doc.grammar is None:
            return ""
        res: str = doc.grammar.marker_categories.get(e.get("style", ""), "")
        return res

    def _reversify(self, doc: Any, r: Union[Ref, RefRange], pvrs: "Versification") -> None:
        """ Changes the fragment doc, for ref r in versification pvrs, into the
            module's versification. reversify needs the chapter the fragment
            starts in, so it gets one for the while if it doesn't start with one;
            then a chapter that holds no verse, or a first chapter that doesn't
            start at verse 1, goes. """
        root = doc.getroot()
        body = [c for c in root if c.tag != "book" and self._cat(doc, c) != "header"]
        added = not len(body) or body[0].tag != "chapter"
        if added:
            root.insert(list(root).index(body[0]) if len(body) else len(root),
                        root.makeelement("chapter", {"style": "c", "number": str(r.first.chapter)}))
        doc.reversify(pvrs, self._vrs())
        if added:
            kids = list(root)
            chaps = [i for i, c in enumerate(kids) if c.tag == "chapter"]
            for n, i in enumerate(chaps):
                end = chaps[n+1] if n+1 < len(chaps) else len(kids)
                verses = [v for c in kids[i+1:end] for v in c.iter("verse")]
                if not verses or (n == 0 and not re.match(r"1\b", verses[0].get("number", ""))):
                    root.remove(kids[i])

    def _refs(self, ref: str, env: Optional[Environment]) -> RefList:
        """ Parses a reference list, which may use the local book names of env,
            in the module's versification """
        refs = RefList(ref, env=env, versification=self._vrs())
        if not len(refs):
            raise ModuleError("Empty reference")
        return refs

    def _localref(self, ref: str, level: int, lang: Optional[str]) -> str:
        env = self._env(lang)
        return self._refs(ref, env).str(env=env, level=level)

    @modulefn("a")
    def fn_a(self, ref: str, lang: Optional[str] = None) -> str:
        """ $a(ref, [lang]): abbreviated localised form of a reference """
        return self._localref(ref, 0, lang)

    @modulefn("s")
    def fn_s(self, ref: str, lang: Optional[str] = None) -> str:
        """ $s(ref, [lang]): short localised form of a reference """
        return self._localref(ref, 1, lang)

    @modulefn("")
    def fn_refform(self, ref: str, lang: Optional[str] = None) -> str:
        """ $(ref, [lang]): the reference in the form $refform gives: a, s or l
            (default s) """
        form = self.getvar("refform", self._lang(lang), "").strip() or "s"
        level = {"a": 0, "s": 1, "l": 2}.get(form, None)
        if level is None:
            raise ModuleError(f"Bad $refform {form!r}: a, s or l")
        return self._localref(ref, level, lang)

    @modulefn("l")
    def fn_l(self, ref: str, lang: Optional[str] = None) -> str:
        """ $l(ref, [lang]): long localised form of a reference """
        return self._localref(ref, 2, lang)

    @modulefn("r")
    def fn_r(self, ref: str, path: Optional[str] = None, lang: Optional[str] = None) -> str:
        """ $r(ref, [path], [lang]): the canonical form of a reference list, which
            may use local book names, or the part of it that path selects """
        refs = self._refs(ref, self._env(lang))
        return self._refpath(refs, path or "")

    _refparts = ("book", "chapter", "verse")

    def _refpath(self, refs: RefList, path: str) -> str:
        """ Follows a $r path of dot separated parts. On the list, a number (from
            0, negative from the end), first or last chooses a range; on a range,
            first or last chooses its start or end reference; book, chapter or
            verse gives that part of a reference, of the end of a range or list. """
        cur: Any
        cur, depth = refs, 0        # depth: 0 list, 1 range, 2 reference, 3 part
        for p in (x.strip() for x in path.split(".")):
            if not p:
                continue
            if depth == 3:
                raise ModuleError(f"Nothing can follow a part in $r path {path!r}")
            if p in self._refparts:
                if depth == 0:
                    cur = cur[-1]
                if depth <= 1:
                    cur = cur.last.end()
                v = getattr(cur, p, None)
                if p == "verse" and v is not None and cur.subverse:
                    v = f"{v}{cur.subverse}"
                cur, depth = ("" if v is None else str(v)), 3
            elif p in ("first", "last"):
                if depth == 0:
                    cur = cur[0 if p == "first" else -1]
                elif depth == 1:
                    cur = cur.first.start() if p == "first" else cur.last.end()
                depth = min(depth + 1, 2)
            elif depth == 0 and re.fullmatch(r"[+-]?\d+", p):
                i = int(p)
                if not -len(cur) <= i < len(cur):
                    raise ModuleError(f"No range {i} in {cur.str()}")
                cur, depth = cur[i], 1
            else:
                raise ModuleError(f"Bad part {p!r} in $r path {path!r}")
        res: str = cur if depth == 3 else cur.str()
        return res

    @modulefn("sub")
    def fn_sub(self, s: str, regex: str, repl: str) -> str:
        """ $sub(string, regex, replacement): as Python's re.sub. A backslash is
            written \\\\ in USFM. """
        try:
            return re.sub(regex, repl, s)
        except re.error as err:
            raise ModuleError(f"Bad regex or replacement in $sub: {err}")

    @modulefn("match")
    def fn_match(self, s: str, regex: str) -> str:
        """ $match(string, regex): searches string, as Python's re.search. Without
            groups in regex, gives 1 or 0. With groups, gives the list of the whole
            match then each group, so item n is group n, or the empty list if there
            is no match. """
        try:
            r = re.compile(regex)
        except re.error as err:
            raise ModuleError(f"Bad regex in $match: {err}")
        m = r.search(s)
        if not r.groups:
            return "1" if m else "0"
        if m is None:
            return ""
        return self._list(g or "" for g in (m.group(0),) + m.groups())

    @modulefn("e")
    def fn_e(self, s: str) -> str:
        """ $e(string): expands string, such as the contents of a quoted literal """
        return self.evaluate(s)

    @modulefn("get")
    def fn_get(self, name: str, lang: Optional[str] = None, default: Optional[str] = None) -> str:
        """ $get(name, [lang], [default]): reads a variable """
        return self.getvar(name, lang or "*", default)

    def _items(self, s: str) -> List[str]:
        """ The items of a list. The empty string is the empty list. """
        return s.split(self.listsep) if s else []

    def _list(self, items: Iterable[str]) -> str:
        return self.listsep.join(items)

    def _isdict(self, items: List[str]) -> bool:
        return all(self.pairsep in i for i in items)

    def _keyindex(self, items: List[str], key: str) -> Optional[int]:
        """ The index of the item of a dict with key, or None """
        return next((j for j, i in enumerate(items) if i.split(self.pairsep, 1)[0] == key), None)

    @staticmethod
    def _int(s: str, fn: str) -> int:
        try:
            return int(s)
        except ValueError:
            raise ModuleError(f"${fn} needs a number, not {s!r}")

    @modulefn("list")
    def fn_list(self, *args: str) -> str:
        """ $list(item, ...): a list of the items, splicing in the items of lists """
        return self._list(i for a in args for i in self._items(a))

    @modulefn("split")
    def fn_split(self, s: str, delim: str = ",") -> str:
        """ $split(string, [delimiter]): a list of the parts of string """
        if not delim:
            raise ModuleError("$split has an empty delimiter")
        return self._list(s.split(delim)) if s else ""

    @modulefn("join")
    def fn_join(self, joiner: str, *args: str) -> str:
        """ $join(joiner, item, ...): the items, and the items of lists, joined """
        return joiner.join(i for a in args for i in self._items(a))

    @modulefn("strip")
    def fn_strip(self, s: str) -> str:
        """ $strip(list): strips whitespace from each item """
        return self._list(i.strip() for i in self._items(s))

    @modulefn("len")
    def fn_len(self, s: str) -> str:
        """ $len(list): the number of items in a list or dict """
        return str(len(self._items(s)))

    @modulefn("range")
    def fn_range(self, *args: str) -> str:
        """ $range([first], last, [step]): a list of the numbers from first (0) up
            to but not including last """
        if not 1 <= len(args) <= 3:
            raise ModuleError(f"Wrong number of arguments ({len(args)}) to $range")
        vals = [self._int(a, "range") for a in args]
        if len(vals) == 3 and vals[2] == 0:
            raise ModuleError("$range step is 0")
        return self._list(str(i) for i in range(*vals))

    @modulefn("dict")
    def fn_dict(self, keystr: str, values: Optional[str] = None) -> str:
        """ $dict(list, [values]): a dict from a list of key, value, key, value...
            or from a list of keys and a list of values or a single value for all """
        keys = self._items(keystr)
        if values is None:
            if len(keys) % 2:
                raise ModuleError("$dict needs a value for each key")
            keys, vals = keys[::2], keys[1::2]
        else:
            vals = self._items(values)
            if len(vals) == 1:
                vals = vals * len(keys)
            elif len(vals) != len(keys):
                raise ModuleError(f"$dict has {len(keys)} keys and {len(vals)} values")
        return self._list(k + self.pairsep + v for k, v in zip(keys, vals))

    @modulefn("iget")
    def fn_iget(self, value: str, index: str, default: Optional[str] = None) -> str:
        """ $iget(list, index, [default]): the item at a 0 based index in a list, or
            with a key in a dict """
        items = self._items(value)
        if items and self._isdict(items):
            j = self._keyindex(items, index)
            if j is not None:
                return items[j].split(self.pairsep, 1)[1]
        else:
            i = self._int(index, "iget")
            if -len(items) <= i < len(items):
                return items[i]
        if default is None:
            raise ModuleError(f"No item {index!r}")
        return default

    _numre = re.compile(r"\s*[+-]?(\d+(\.\d*)?|\.\d+)\s*")
    _falses = ("", "0", "f", "false", "n", "no")

    def _num(self, s: str) -> Optional[Union[int, float]]:
        """ The number s holds, or None """
        if not self._numre.fullmatch(s):
            return None
        return float(s) if "." in s else int(s)

    @staticmethod
    def _numstr(v: Union[int, float]) -> str:
        """ The shortest form of a number: 4/2 is 2 """
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        return str(v)

    @classmethod
    def _truth(cls, s: str) -> bool:
        """ Whether a condition is true: anything but empty, 0, f, false, n, no """
        return s.strip().lower() not in cls._falses

    def _natkey(self, s: str) -> List[Tuple[int, int, str]]:
        """ Natural ordering: runs of digits compare as numbers """
        return [(0, int(r), "") if r.isdigit() else (1, 0, r) for r in re.split(r"(\d+)", s) if r]

    def _compare(self, a: str, b: str) -> int:
        na, nb = self._num(a), self._num(b)
        ka: Any
        kb: Any
        ka, kb = (na, nb) if na is not None and nb is not None else (self._natkey(a), self._natkey(b))
        res: int = (ka > kb) - (ka < kb)
        return res

    _comparisons: Dict[str, Callable[[int], bool]] = {"<": lambda c: c < 0, ">": lambda c: c > 0, "=": lambda c: c == 0,
                    "!=": lambda c: c != 0}
    _arith: Dict[str, Callable[[Union[int, float], Union[int, float]], Union[int, float]]] = {"+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b,
              "/": lambda a, b: a / b, "//": lambda a, b: a // b, "%": lambda a, b: a % b}

    @modulefn("op")
    def fn_op(self, op: str, *vals: str) -> str:
        """ $op(op, val, ...): applies op to the values. Arithmetic (+ - * / // %)
            reduces across them, comparisons (< > = !=) take two. """
        op = op.strip()
        if op in self._comparisons:
            if len(vals) != 2:
                raise ModuleError(f"$op({op}) compares 2 values, not {len(vals)}")
            return "1" if self._comparisons[op](self._compare(*vals)) else "0"
        if op not in self._arith:
            raise ModuleError(f"Unknown operator {op!r}")
        if not vals:
            raise ModuleError(f"$op({op}) has no values")
        nums = [self._num(v) for v in vals]
        if op == "+" and any(self.listsep in v for v in vals):
            return self._list(i for v in vals for i in self._items(v))
        if op == "+" and None in nums:
            return "".join(vals)
        if op == "*" and nums[0] is None:
            counts = [n for n in nums[1:] if isinstance(n, int) and n >= 0]
            if len(counts) != len(nums) - 1:
                raise ModuleError(f"$op(*) repeats a string a whole number of times")
            count = 1
            for c in counts:
                count *= c
            if self.listsep in vals[0]:
                return self._list(self._items(vals[0]) * count)
            return vals[0] * count
        if None in nums:
            bad = vals[nums.index(None)]
            raise ModuleError(f"$op({op}) needs numbers, not {bad!r}")
        res = cast(Union[int, float], nums[0])              # no None in nums, from the check above
        for n in cast(List[Union[int, float]], nums[1:]):
            try:
                res = self._arith[op](res, n)
            except ZeroDivisionError:
                raise ModuleError(f"$op({op}) divides by 0")
        return self._numstr(res)

    @modulefn("bool")
    def fn_bool(self, val: str) -> str:
        """ $bool(val): 0 if val is false (see _truth), else 1 """
        return "1" if self._truth(val) else "0"

    @modulefn("not")
    def fn_not(self, cond: str) -> str:
        """ $not(cond): 1 if cond is false, else 0 """
        return "0" if self._truth(cond) else "1"

    @modulefn("and", lazy=True)
    def fn_and(self, *conds: Callable[[], str]) -> str:
        """ $and(cond, ...): 1 if all the conditions are true. Stops at the first false one. """
        return "1" if all(self._truth(c()) for c in conds) else "0"

    @modulefn("or", lazy=True)
    def fn_or(self, *conds: Callable[[], str]) -> str:
        """ $or(cond, ...): 1 if any condition is true. Stops at the first true one. """
        return "1" if any(self._truth(c()) for c in conds) else "0"

    @modulefn("if", lazy=True)
    def fn_if(self, cond: Callable[[], str], then: Callable[[], str],
              otherwise: Optional[Callable[[], str]] = None) -> str:
        """ $if(cond, then, [else]): then if cond is true, else the else value. Only
            the value chosen is evaluated. """
        if self._truth(cond()):
            return then()
        return otherwise() if otherwise is not None else ""

    @modulefn("rall")
    def fn_rall(self, ref: str, level: Optional[str] = None) -> str:
        """ $rall(ref, [level]): a list of the books (b), chapters (c) or verses (v)
            in a canonical ref list, or with no level its ranges. Partial books
            and chapters stay as ranges. """
        if not ref.strip():
            return ""                   # no references, so the empty list
        refs = self._refs(ref, None)
        items = {None: lambda: refs, "": lambda: refs, "b": refs.allbooks,
                 "c": refs.allchaps, "v": refs.allrefs}.get(level, None)
        if items is None:
            raise ModuleError(f"Bad level {level!r} to $rall")
        return self.listsep.join(r.str() for r in items())

    _quotedre = re.compile(r"""("[^"]*"|'[^']*')|\s+""")

    @classmethod
    def _nospace(cls, s: str) -> str:
        """ s without whitespace, except in quotes """
        return cls._quotedre.sub(lambda m: m.group(1) or "", s)

    @modulefn("ldml")
    def fn_ldml(self, path: str, lang: Optional[str] = None) -> str:
        """ $ldml(path, [lang]): the text of the element at path (with no whitespace
            outside quotes) in the flattened LDML for lang (default $LANG) """
        from usfmtc.ldml import getFlatLdml
        lang = self._lang(lang)
        if lang == "*":
            raise ModuleError("No language for $ldml")
        path = self._nospace(path)
        if lang not in self.ldmls:
            try:
                self.ldmls[lang] = getFlatLdml(lang, **self.ldmlopts)
            except Exception as err:
                note(err, f"getting the LDML for {lang}")
                raise
        try:
            e = self.ldmls[lang].getroot().find(path)
        except Exception as err:
            note(err, f"in LDML path {path}")
            raise
        if e is None:
            raise ModuleError(f"Nothing at {path} in the LDML for {lang}")
        return (e.text or "").strip()

    @modulefn("reftext")
    def fn_reftext(self, ref: str) -> str:
        """ $reftext(ref): the plain text of the scripture of a reference list, read
            in $LANG. It comes from the module's project, or from the project of a
            reference's product. """
        res: List[str] = []
        for r in self._refs(ref, self._env(None)):
            doc, pr, pvrs = self._torefs(r, self._project(r.first.product))
            res.append(doc.gettext(pr))
        return " ".join(t for t in res if t)

    # \mrefconfig settings and their defaults. notes and milestones are sets of
    # markers to keep, or True for all of them. headings is False for none at the
    # start (before the scripture text), True for all, or the set of heading markers
    # to keep throughout (none of them for "none"). missing is what a reference to
    # a book, chapter or verse that is not in the project gives: an error, or
    # nothing (ignore)
    _refsettings: Dict[str, Any] = {"intro": False, "headings": False, "chapters": True, "verses": True,
                    "notes": set(), "milestones": set(), "autosubverse": False,
                    "missing": "error"}
    _missingvals = ("error", "ignore")

    @staticmethod
    def _mkrset(v: str) -> Union[Literal[True], Set[str]]:
        """ A setting listing markers: true for all of them, false or empty for
            none. (Only the words, since f is a marker.) """
        v = v.strip()
        if v.lower() == "true":
            return True
        if v.lower() == "false":
            return set()
        return set(v.split())

    @staticmethod
    def _headingset(v: str) -> Union[bool, Set[str]]:
        """ The headings setting: true or false, else the heading markers to keep, with
            none for "none" """
        v = v.strip()
        if v.lower() in ("true", "false", ""):
            return v.lower() == "true"
        if v.lower() == "none":
            return set()
        return set(v.split())

    @modulems("mrefconfig")
    def ms_mrefconfig(self, e: Any) -> None:
        """ \\mrefconfig|name="configid" settings\\*: defines the settings of a
            config for \\mref. Settings not given take their defaults. """
        name = self._attr(e, "name").strip() or "default"
        conf = dict(self._refsettings)
        for k in e.keys():
            if k in ("style", "name"):
                continue
            if k not in conf:
                raise ModuleError(f"Unknown \\mrefconfig setting {k}")
            v = self._attr(e, k)
            if k == "headings":
                conf[k] = self._headingset(v)
            elif k == "missing":
                conf[k] = v.strip().lower() or "error"
                if conf[k] not in self._missingvals:
                    raise ModuleError(f"Bad \\mrefconfig missing={v!r}: one of {', '.join(self._missingvals)}")
            else:
                conf[k] = self._mkrset(v) if isinstance(conf[k], set) else self._truth(v)
        self.refconfigs[name] = conf

    @modulems("mref")
    def ms_mref(self, e: Any) -> List[Any]:
        """ \\mref|ref="refs" [config="configid"] [lang="tag"]\\*: inserts the
            scripture of refs, read in lang (default $LANG), from the module's
            project or the projects of their products. Its $ are not expanded. """
        ref = (self._attr(e, "ref") or self._attr(e, "_unknown_")).strip()
        if not ref:
            raise ModuleError("\\mref has no ref")
        cname = self._attr(e, "config").strip() or "default"
        conf = self.refconfigs.get(cname, None)
        if conf is None:
            raise ModuleError(f"No \\mrefconfig {cname}")
        res: List[Any] = []
        last: Optional[Tuple["Project", Optional[str]]] = None         # the project and book of the previous ref
        for r in self._refs(ref, self._env(self._attr(e, "lang").strip() or None)):
            project = self._project(r.first.product)
            if conf["missing"] == "ignore" and project.books.getusx(r.first.book) is None:
                continue
            doc, pr, pvrs = self._torefs(r, project)
            first = last != (project, r.first.book)     # the intro comes once per book
            sub = doc.getrefs(pr, addintro=conf["intro"] and first, titles=conf["intro"] and first,
                              headers=True, chapters=conf["chapters"], missing=conf["missing"])
            if len(sub.getroot()) < 2:      # only the book: its start is not in the book
                continue
            last = (project, r.first.book)
            if conf["autosubverse"]:
                self._subverses(sub, pr, e)
            if pvrs is not None:        # into the module's versification
                self._reversify(sub, pr, pvrs)
            vidp = self._setocc(sub, pr)
            if vidp is not None and self.hlevel is not None:
                self._seth(vidp, project, pr.first.book, self.hlevel)
            if not res and vidp is not None:    # each \\mref starts its own context
                self._forcevid(sub.getroot(), vidp)
            res.append(self._filterrefs(sub, conf))
        return res

    def _versepara(self, doc: Any, ref: Ref, letter: str, e: Any, atend: bool = False) -> Tuple[Any, Any, Any]:
        """ The top level paragraph of doc holding ref's verse, that verse, and
            the paragraph that is the verse's nth (letter a is the first). The
            first is the one holding the verse; each verse paragraph after it
            that doesn't start with another verse starts the next, skipping
            headings and empty ones (\\b). The verse is the first of its number
            in doc, or the last if atend: the passage may have no \\c to tell
            chapters apart. If the verse has too few paragraphs, warns, for
            \\mref e, and gives None for the nth (the whole verse). """
        assert ref.verse is not None    # callers check it
        kids = list(doc.getroot())
        found = [(i, v) for i, k in enumerate(kids) if k.tag == "para"
                    for v in k.iter("verse") if self._vnums(v)[0] <= ref.verse <= self._vnums(v)[1]]
        if not found:
            return None, None, None
        start, verse = found[-1] if atend else found[0]
        n = ord(letter) - ord("a")
        paras = [kids[start]]
        for k in kids[start+1:]:
            if len(paras) > n or k.tag == "chapter" or (k.tag == "para" and self._startsverse(k)):
                break
            if self._cat(doc, k) == "versepara" and ((k.text or "").strip() or len(k)):
                paras.append(k)
        if len(paras) <= n:
            warn = (f"Warning: {ref.book} {ref.chapter}:{ref.verse} has only {len(paras)} paragraph(s), "
                    f"so {ref.verse}{letter} is the whole verse", self._lineof(e))
            if warn not in self.errors:     # a single 7c looks for it twice
                self.errors.append(warn)
            return kids[start], verse, None
        return kids[start], verse, paras[n]

    @staticmethod
    def _vnums(v: Any) -> Tuple[int, int]:
        """ The first and last verse of a verse element's number """
        nums = [int(x) for x in re.findall(r"\d+", v.get("number", ""))[:2]] or [0]
        return nums[0], nums[-1]

    @staticmethod
    def _startsverse(p: Any) -> bool:
        """ Whether paragraph p starts with a verse """
        return not (p.text or "").strip() and len(p) > 0 and p[0].tag == "verse"

    def _subverses(self, doc: Any, r: Union[Ref, RefRange], e: Any) -> None:
        """ autosubverse: cuts the passage doc of ref r down to the paragraphs its
            verse letters name: 7b is the second paragraph of verse 7. A range
            ending at 7b ends after it, and one starting at 7c starts there, which
            then begins with verse 7's number and vid. """
        root = doc.getroot()
        last, first = r.last, r.first
        if last.subverse and last.verse is not None:
            _, _, endp = self._versepara(doc, last, last.subverse, e, atend=True)
            if endp is not None:
                for k in list(root)[list(root).index(endp)+1:]:
                    root.remove(k)
        if first.subverse and first.verse is not None and first.subverse > "a":
            vp, v, startp = self._versepara(doc, first, first.subverse, e)
            if startp is None or startp is vp:
                return
            kids = list(root)
            for k in kids[:kids.index(startp)]:     # with the headings before the verse
                if k.tag not in ("book", "chapter") and self._cat(doc, k) not in ("header", "title", "introduction"):
                    root.remove(k)
            v.parent.remove(v)
            v.tail, startp.text = startp.text, None
            startp.insert(0, v)
            v.parent = startp
            for a in ("vid", "occ"):
                if a in vp.attrib:
                    startp.set(a, vp.get(a))

    @classmethod
    def _isblock(cls, e: Any) -> bool:
        """ Whether e goes between paragraphs: a block or a \\vid milestone """
        return e.tag in cls._blocktags or (e.tag == "ms" and e.get("style") == "vid")

    @staticmethod
    def _forcevid(root: Any, p: Any) -> None:
        """ Puts an explicit \\vid milestone before p, which starts an \\mref, in place
            of p's vid and occ, so that it is always written """
        attrs = {"style": "vid", "ref": p.attrib.pop("vid")}
        for k in ("occ", "h"):
            if k in p.attrib:
                attrs[k] = p.attrib.pop(k)
        root.insert(list(root).index(p), p.__class__("ms", attrs, parent=root))

    @staticmethod
    def _seth(p: Any, project: "Project", book: Optional[str], level: int) -> None:
        """ Gives the paragraph p with the passage's vid the running header (h) of
            its book, as the project the scripture comes from names it at level """
        assert book is not None     # a passage's reference has a book
        name = project.refenv.localbook(book, level)
        if name and name != book:
            p.set("h", name)

    def _setocc(self, doc: Any, r: Union[Ref, RefRange]) -> Any:
        """ Marks the passage's \\vid with occ="n" when it has verses the module has
            already given, so that each of its verses has an occurrence of its own.
            The first occurrence has no occ. A passage starting at a chapter has no
            \\vid from getrefs, so its first paragraph with a verse is given one. The
            USFM writer decides whether a \\vid is needed. Returns the paragraph
            with the vid, or None if the passage has no verses.
            NB: verseoccs is for the whole module and keyed without the project or
            language, so a polyglot giving the same verse in parallel texts would
            number them as further occurrences (see the spec's Outstanding Issues). """
        verses = []
        book, chap = r.first.book, r.first.chapter
        first = None            # the first paragraph with a verse, and its first verse
        for e in doc.getroot().iter():
            if e.tag == "chapter":
                chap = int(e.get("number", chap))
            elif e.tag == "verse":
                verses.append((book, chap, e.get("number", "")))
                if first is None:
                    p = e
                    while p.parent is not None and p.parent is not doc.getroot():
                        p = p.parent
                    first = (p, f"{book} {chap}:{e.get('number', '')}")
        occ = 1 + max((self.verseoccs.get(v, 0) for v in verses), default=0)
        for v in verses:
            self.verseoccs[v] = occ
        vidp = next((e for e in doc.getroot() if "vid" in e.attrib), None)
        if vidp is None and first is not None and first[0].tag == "para":
            vidp = first[0]
            vidp.set("vid", first[1])
        if vidp is not None and occ > 1:
            vidp.set("occ", str(occ))
        return vidp

    @staticmethod
    def _chaptervids(root: Any) -> None:
        """ Without its chapters, a passage needs a vid where each starts, on the
            first paragraph with a verse after it, else the verse numbers that
            follow would be taken as the previous chapter's. It has the passage's
            occ. """
        book = next((c.get("code") for c in root if c.tag == "book"), None)
        occ = next((c.get("occ") for c in root if "occ" in c.attrib), None)
        kids = list(root)
        for i, c in enumerate(kids):
            if c.tag != "chapter" or book is None:
                continue
            for p in kids[i+1:]:
                v = next(p.iter("verse"), None) if p.tag == "para" else None
                if p.tag == "chapter" or v is not None:
                    if v is not None and "vid" not in p.attrib:
                        p.set("vid", f"{book} {c.get('number')}:{v.get('number')}")
                        if occ is not None:
                            p.set("occ", occ)
                    break

    def _filterrefs(self, doc: Any, conf: Dict[str, Any]) -> Any:
        """ The root of a document from getrefs, without what conf leaves out """
        root = doc.getroot()
        if not conf["chapters"]:
            self._chaptervids(root)
        for c in list(root):        # the book and its headers
            if c.tag == "book" or self._cat(doc, c) == "header":
                root.remove(c)
            elif "vid" in c.attrib and not conf["verses"]:     # no verses to identify
                del c.attrib["vid"]
                c.attrib.pop("occ", None)
        hs = conf["headings"]
        if hs is False:             # headings at the start, before the scripture text
            for c in list(root):
                cat = self._cat(doc, c)
                if cat == "sectionpara" and c.find(".//verse") is None:
                    root.remove(c)
                elif c.tag != "chapter" and cat not in ("title", "introduction"):
                    break
        elif hs is not True:        # only the heading markers listed, wherever they are
            for c in list(root):
                if self._cat(doc, c) == "sectionpara" and c.find(".//verse") is None \
                        and c.get("style", "") not in hs:
                    root.remove(c)
        def keep(mkrs: Union[Literal[True], Set[str]], el: Any) -> bool:
            return mkrs is True or el.get("style", "") in mkrs
        for el in list(root.iter()):
            if el is root or el.parent is None:
                continue
            if (el.tag == "chapter" and not conf["chapters"]) \
                    or (el.tag == "verse" and not conf["verses"]) \
                    or (el.tag == "note" and not keep(conf["notes"], el)) \
                    or (el.tag == "ms" and el.get("style") != "vid" and not keep(conf["milestones"], el)):
                self._replace(el.parent, el, "")
        return root

    def _target(self, e: Any) -> Tuple[str, str]:
        """ The var and lang (default "*") of an assigning milestone """
        name = self._attr(e, "var").strip()
        if not name:
            raise ModuleError(f"\\{e.get('style')} has no var")
        return name, self._attr(e, "lang").strip() or "*"

    @modulems("mlet")
    def ms_mlet(self, e: Any) -> None:
        """ \\mlet|var="name" val="value" [lang="tag"]\\*: assignment """
        name, lang = self._target(e)
        self.setvar(name, self._attr(e, "val"), lang)

    @modulems("mlet-s", end="mlet-e")
    def ms_mlet_s(self, e: Any) -> None:
        """ \\mlet-s|var="name" [lang="tag"]\\*..\\mlet-e\\*: assigns the expanded
            contents of the block, as USFM text """
        name, lang = self._target(e)
        self.setvar(name, self._usfm(self._runblock(e)).strip(), lang)

    @modulems("miset")
    def ms_miset(self, e: Any) -> None:
        """ \\miset|var="name" index="i" val="value" [lang="tag"]\\*: sets item i of
            a list, or key i of a dict, adding it if it is missing """
        self._iset(e, self._attr(e, "val"))

    @modulems("miset-s", end="miset-e")
    def ms_miset_s(self, e: Any) -> None:
        """ \\miset-s|var="name" index="i" [lang="tag"]\\*..\\miset-e\\*: sets the item
            to the expanded contents of the block, as USFM text """
        self._iset(e, self._usfm(self._runblock(e)).strip())

    def _iset(self, e: Any, value: str) -> None:
        style = e.get("style")
        name, lang = self._target(e)
        index = self._attr(e, "index").strip()
        if self.listsep in value or self.pairsep in value:
            raise ModuleError(f"\\{style} can't set an item to a list")
        items = self._items(self.getvar(name, lang, ""))
        isnum = re.fullmatch(r"[+-]?\d+", index) is not None
        if self._isdict(items) and (items or not isnum):
            if self.listsep in index or self.pairsep in index:
                raise ModuleError(f"\\{style} can't use a list as a key")
            pair = index + self.pairsep + value
            j = self._keyindex(items, index)
            if j is None:
                items.append(pair)
            else:
                items[j] = pair
        else:
            if not isnum:
                raise ModuleError(f"A list index must be a number, not {index!r}")
            i = int(index)
            if i < 0:
                if i < -len(items):
                    raise ModuleError(f"No item {i} in a list of {len(items)}")
                i += len(items)
            items.extend([""] * (i + 1 - len(items)))     # a later index extends the list
            items[i] = value
        self.setvar(name, self._list(items), lang)

    @modulems("mdef-s", end="mdef-e")
    def ms_mdef_s(self, e: Any) -> None:
        """ \\mdef-s|name="name" args="a, b, rest…"\\*..\\mdef-e\\*: defines the macro
            $name. Top level ones are entered before the walk and removed here. """
        if e not in self.topdefs:
            raise ModuleError("\\mdef-s must be at the top level")

    @modulems("mif-s", end="mif-e", middle="melse")
    def ms_mif_s(self, e: Any) -> List[Any]:
        """ \\mif-s|cond="cond"\\*..[\\melse\\*..]\\mif-e\\*: expands the block if
            cond is true, else what follows \\melse """
        cond = self._truth(self._attr(e, "cond"))
        if cond:
            return [self._runblock(e)]      # which removes the \\melse part
        for m in self._blockiter(e):
            if m.tag == "ms" and m.get("style", None) == "melse":
                return [self._runblock(m)]
        return []

    @modulems("melse")
    def ms_melse(self, e: Any) -> str:
        """ \\melse\\*: the else part of a true \\mif-s, which is dropped, or a
            stray one, already reported """
        return ""

    def _blockiter(self, e: Any) -> Iterator[Any]:
        """ Iterates the contents of block e, without going into the blocks in it """
        for c in e:
            yield c
            if not (c.tag == "ms" and c.get("style", None) in self.blocks):
                yield from self._blockiter(c)

    @modulems("mfor-s", end="mfor-e")
    def ms_mfor_s(self, e: Any) -> List[Any]:
        """ \\mfor-s|var="name" list="list" [slice="slice"] [index="name"]\\*..\\mfor-e\\*:
            expands the block once for each item in list, with var bound to the
            item, and index (if given) to its 0 based position, in the enclosing
            frame. A dict item is bound as a [key, value] list. """
        name = self._attr(e, "var").strip()
        if not name:
            raise ModuleError("\\mfor-s has no var")
        iname = self._attr(e, "index").strip()
        items = self._items(self._attr(e, "list"))
        items = self._slice(items, self._attr(e, "slice").strip())
        items = [i.replace(self.pairsep, self.listsep, 1) for i in items]
        frame = self.frames[-1]
        names = [n for n in (name, iname) if n]
        saved = {n: frame.get(n, None) for n in names}
        res = []
        try:
            for i, item in enumerate(items):
                frame[name] = {"*": item}
                if iname:
                    frame[iname] = {"*": str(i)}
                try:
                    res.append(self._runblock(e))
                except Exception as err:
                    note(err, f"with ${name}={self._brief(item)!r} (item {i})")
                    raise
        finally:
            for n, v in saved.items():
                if v is None:
                    frame.pop(n, None)
                else:
                    frame[n] = v
        return res

    def _slice(self, items: List[str], spec: str) -> List[str]:
        """ Applies an \\mfor slice: keys or values of a dict, or a Python
            start:stop:step slice of any list """
        if not spec:
            return items
        if spec in ("keys", "values"):
            if not self._isdict(items):
                raise ModuleError(f"slice=\"{spec}\" of a list that is not a dict")
            return [i.split(self.pairsep, 1)[spec == "values"] for i in items]
        parts = spec.split(":")
        try:
            if not 2 <= len(parts) <= 3:
                raise ValueError
            return items[slice(*(int(p) if p.strip() else None for p in parts))]
        except ValueError:
            raise ModuleError(f"Bad slice {spec!r}")
