#!/usr/bin/python3

import re, logging
from dataclasses import dataclass
from typing import Any, Callable
import xml.etree.ElementTree as et
import regex
import usfmtc.validating.rngparser as usfmp
from usfmtc.xmlutils import ParentElement

logger = logging.getLogger("sfmparser")

class GlobalState(usfmp.GlobalState):
    ''' text based global state '''
    def __init__(self, txt: str, timeout: float = 1e7) -> None:
        super().__init__(timeout=timeout)
        self.str = txt
        self.captures: list[list[Any]] = []
        self.refs: dict[str, Any] = {}

    def __getitem__(self, key: Any) -> Any:
        return self.str[key]

    def __call__(self) -> str:
        return self.str

    def _ensure(self, index: int) -> None:
        if index >= len(self.captures):
            #self.captures.extend([""] * (index - len(self.captures) + 1))
            self.captures += [[[]] for i in range(index - len(self.captures) + 1)]

    def capture(self, index: int, txt: Any) -> None:
        self._ensure(index)
        if isinstance(txt, (list, tuple)):
            txt = "".join(txt)
        logger.debug(f"Capture[{index}][{len(self.captures[index])-1}] = '{txt}'")
        self.captures[index][-1] = txt

    def init(self, index: int, txt: str) -> None:
        self._ensure(index)
        logger.debug(f"Init capture[{index}][{len(self.captures[index])}]")
        self.captures[index].append("")

    def release(self, index: int) -> None:
        self.captures[index].pop()
        logger.debug(f"Pop capture[{index}][{len(self.captures[index])}]")

    def getcapture(self, index: int) -> Any:
        logger.debug(f"Get capture[{index}][{len(self.captures[index])}] = '{self.captures[index][-1]}'")
        return self.captures[index][-1]

    def pop(self) -> list[Any]:
        return self.captures.pop()

    def getref(self, name: str) -> Any:
        return self.refs.get(name)


class Group(usfmp.Group):

    def _returnRes(self, res: Any, s: usfmp.State) -> Any:
        res = super()._returnRes(res, s)
        if res is None:
            return None
        while res is not None and len(res) == 1:
            if isinstance(res, (str, Attribute, Element)):
                break
            res = res[0]
        final = self.result(res, self) if self.result is not None else res
        if self.capture and final is not None:
            s.gs.capture(self.capture, final)
        return final


class String(usfmp.Parser):
    def __init__(self, reg: str, dump: bool = False, **kw: Any) -> None:
        self.keep = not dump
        def text(s: usfmp.State) -> tuple[str | None, usfmp.State]:
            m = regex.match(self.re, s.gs(), pos=s.pos)
            if not m:
                raise usfmp.NoParseError(f'String ({self.re}) not found', s)
            return (m.group(1) if self.keep else None, s.extend(m.end()-s.pos))
        super().__init__(text, **kw)
        reg = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m:chr(int(m.group(1), 16)), reg)
        reg = re.sub(r"\\U([0-9a-fA-F]{8})", lambda m:chr(int(m.group(1), 16)), reg)
        self.re = reg if dump else "(" + reg + ")"
        self.name = "/" + reg + "/"

    def __repr__(self) -> str:
        return self.asstr()

    def asstr(self, context: usfmp.PrintContext | None = None) -> str:
        return '/{}/{}'.format(self.re, "!" if self.keep else "")

    def merge(self, other: usfmp.Parser, mode: str | None = None) -> tuple[usfmp.Parser, ...]:
        if not isinstance(other, String):
            return super().merge(other, mode=mode)
        if mode and "|" in mode:
            ore = other.re[1:-1] if other.re.startswith("(") and other.re.endswith(")") else other.re
            if self.re.startswith("(") and self.re.endswith(")"):
                self.re = self.re[:-1] + "|" + ore + ")"
            else:
                self.re = "(" + self.re + "|" + ore + ")"
        elif self.keep and other.keep:
            return super().merge(other, mode=mode)
        else:
            self.re += other.re
        self.name = "/" + self.re + "/"
        self.keep |= other.keep
        return (self,)

    def empty(self) -> bool:
        return len(self.name) == 0


class Reference(usfmp.Parser):
    def __init__(self, index: int, **kw: Any) -> None:
        self.backref = index
        def test(s: usfmp.State) -> tuple[Any, usfmp.State]:
            v = s.gs.getcapture(self.backref)
            if s.gs().startswith(v, s.pos):
                return(v if not kw.get('dump', False) else None, s.extend(len(v)))
            else:
                raise usfmp.NoParseError(f'String from backref (v) not found', s)
        super().__init__(test, **kw)

    def __repr__(self) -> str:
        return "\u21D0{}".format(self.backref)

    def asstr(self, context: usfmp.PrintContext | None = None) -> str:
        return "\u21D0{}".format(self.backref)


@dataclass
class Attribute:
    name: str
    value: str
    override: str | None

    def __init__(self, name: str, value: Any, override: str | None, **kw: Any) -> None:
        self.override = override
        if isinstance(value, list):
            if len(value) > 1:
                self.name, self.value = value
                return
            else:
                value = value[0]
        self.name = name
        self.value = value

    def __len__(self) -> int:
        return 1


class Element(list[Any]):
    def __init__(self, *a: Any, name: str | None = None, propmap: dict[str, str] | None = None, **kw: Any) -> None:
        self.name = name
        self.attributes: dict[str, Any] = {}
        self.propmap = propmap
        self.kw = kw
        for e in a:
            self._append(e)
        if usfmp.Parser.debug:
            logger.debug(f"Create Element({self})")

    def _append(self, e: Any) -> None:
        if isinstance(e, Attribute):
            if self.propmap is not None and e.override is not None and e.name == "_default":
                self.attributes[self.propmap.get(self.attributes[e.override], e.name)] = e.value
            else:
                self.attributes[e.name] = e.value
        elif isinstance(e, list) and not isinstance(e, Element):
            for c in e:
                self._append(c)
        else:
            self.append(e)

    def asEt(self, parent: Any = None, elfactory: Callable[..., Any] | None = None) -> Any:
        if elfactory is None:
            elfactory = ParentElement
        res = elfactory(self.name, attrib=self.attributes, parent=parent)   # type: ignore[arg-type]  # name is always set by elem_start
        if parent is not None:
            parent.append(res)
        def asetchild(c: Any, res: Any) -> None:
            if isinstance(c, str):
                if len(res):
                    res[-1].tail = c if res[-1].tail is None else res[-1].tail + c
                else:
                    res.text = c if res.text is None else res.text + c
            elif isinstance(c, Element):
                c.asEt(res, elfactory=elfactory)
            elif isinstance(c, list):
                for e in c:
                    asetchild(e, res)
        j = self[:]
        self.clear()
        for c in j:
            self._append(c)
        for c in self:
            asetchild(c, res)
        return res

    def __str__(self) -> str:
        return "{}<{}>{}".format(self.name, self.attributes, [str(x) for x in self])

    def __repr__(self) -> str:
        return str(self)


def parseusfm(infilename: Any, parser: usfmp.Parser, timeout: float = 1e7, isdata: bool = True) -> Any:
    if isdata:
        dat = infilename
    elif hasattr(infilename, 'read'):
        dat = infilename.read().decode("utf-8")
    else:
        with open(infilename, encoding="utf-8") as inf:
            dat = inf.read()
    gs = GlobalState(dat, timeout=timeout)
    return parser.parse(usfmp.State(gs))

escapes = {
    '\\' : '\\',
    'n': '\n'
}

def expandescape(s: str) -> str:
    return re.sub(r'\\(.)', lambda m: escapes.get(m.group(1), "\\"+m.group(1)), s)

class UsfmParserBackend:
    # A grammar gives its own terminals (usfm:terminal); one it doesn't give is skipped
    _terminals: dict[str, Callable[..., usfmp.Parser]] = {
        'ws': lambda **kw: String(r"\s", **kw),
    }
    _grouptypes = {
        'sequence': "&",
        'choice': "|",
        'optional': "?",
        'zeroOrMore': "*",
        'oneOrMore': "+"
    }

    def __init__(self) -> None:
        self.references: dict[str, Any] = {}
        self.elements: list[Any] = []
        self.nodes: list[usfmp.Group] = []
        self.defines: dict[str, usfmp.Group] = {}
        self.defstack: list[str] = []
        pass

    def _trimTo(self, curr: usfmp.Group) -> None:
        i = self.nodes.index(curr)
        self.nodes[:] = self.nodes[:i]

    def get_nodename(self) -> dict[str, Any]:
        res = {}
        if len(self.nodes):
            res['to'] = self.nodes[-1].name
        return res

# --- Parser backend API

    def attrib_start(self, parser: Any, e: Any, context: usfmp.Group, name: str, **kw: Any) -> Group:
        if name == "*":
            name = "_default"
        group = Group(name=name, parent=context, mode="&",
                        result=(lambda r,s: Attribute(name, r, kw.get('fallback-from', None))),
                        **self.get_nodename())
        self.nodes.append(group)
        return group

    def attrib_end(self, parser: Any, e: Any, context: usfmp.Group, **kw: Any) -> usfmp.Group:
        self._trimTo(context)
        return context

    def elem_start(self, parser: Any, e: Any, context: usfmp.Group, name: str, **kw: Any) -> Group:
        group = Group(name=name, parent=context, mode="&",
                    result=(lambda r,s: Element(r, name=name, propmap=s.propmap.copy())),
                    **self.get_nodename())
        self.nodes.append(group)
        return group

    def elem_end(self, parser: Any, e: Any, context: usfmp.Group, **kw: Any) -> usfmp.Group:
        self._trimTo(context)
        return context

    def append_seq(self, context: usfmp.Group | None = None, to: str | None = None, **kw: Any) -> Group:
        return Group(parent=context, mode="&", **self.get_nodename(), **kw)

    def append_opt(self, context: usfmp.Group | None = None, to: str | None = None, **kw: Any) -> Group:
        return Group(parent=context, mode="?", **self.get_nodename(), **kw)

    def append_or(self, context: usfmp.Group | None = None, to: str | None = None, **kw: Any) -> Group:
        return Group(parent=context, mode="|", **self.get_nodename(), **kw)

    def append_plus(self, context: usfmp.Group | None = None, to: str | None = None, **kw: Any) -> Group:
        assert context is not None
        bet = context.properties.get("between", None)
        # handle "between"
        return Group(parent=context, mode="+", **self.get_nodename(), **kw)

    def append_star(self, context: usfmp.Group | None = None, to: str | None = None, **kw: Any) -> Group:
        return Group(parent=context, mode="*", **self.get_nodename(), **kw)

    def append_group(self, index: int, context: usfmp.Group | None = None, to: str | None = None, **kw: Any) -> Group:
        group = Group(parent=context, mode="&", **self.get_nodename(), **kw)
        return group

    def append_interleave(self, context: usfmp.Group | None = None, to: str | None = None, **kw: Any) -> Group:
        return Group(parent=context, mode="|+", **self.get_nodename(), **kw)

    def match(self, name: str, context: usfmp.Group, dump: bool = False, to: str | None = None, **kw: Any) -> usfmp.Group:
        if not len(name):
            return context
        res: usfmp.Parser
        if name[0] in "\"'":
            res = String(regex.escape(expandescape(name[1:-1])), parent=context, dump=dump, **self.get_nodename(), **kw)
        elif name.startswith("/"):
            res = String(name[1:-1], parent=context, dump=dump, **self.get_nodename(), **kw)
        else:
            skip: Callable[..., usfmp.Parser] = lambda **kw: usfmp.Skip(**kw)
            res = self._terminals.get(name.lower(), skip)(parent=context, dump=dump, **self.get_nodename(), **kw)
        context.append(res)
        return context

    def terminal(self, name: str, context: usfmp.Group, to: str | None = None, **kw: Any) -> usfmp.Group:
        return self.match(name, context, dump=True, **self.get_nodename(), **kw)

    def backref(self, index: int, context: usfmp.Group | None = None, to: str | None = None, **kw: Any) -> usfmp.Group:
        assert context is not None
        res = Reference(index, parent=context, **self.get_nodename(), **kw)
        context.append(res)
        return context

    def add_terminal(self, name: str, value: str, context: Any, **kw: Any) -> None:
        if value[0] in "\"'":
            res = lambda **kw: String(regex.escape(value[1:-1]), **kw)
        elif value[0].startswith("/"):
            res = lambda **kw: String(value[1:-1], **kw)
        self._terminals[name.lower()] = res

    def add_define(self, name: str, e: Any, context: usfmp.Group | None = None, **kw: Any) -> Group:
        res = self.append_seq(context, inref=name)
        self.defines[name] = res
        return res

    def ref(self, name: str, context: usfmp.Group, **kw: Any) -> usfmp.Group:
        res = self.defines[name]
        context.append(res)
        return res

