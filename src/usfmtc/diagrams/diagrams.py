import usfmtc.diagrams.railroad as rr
import xml.etree.ElementTree as et
from typing import Any, Callable, Dict, List, Optional

usfmns = "{http://usfm.bible/parse/2023}"

CSS_STYLE = '''
    svg.railroad-diagram {{
        background-color: hsl(30,20%,95%);
    }}
    svg.railroad-diagram path {{
        stroke-width: {line-width};
        stroke: black;
        fill: none;
    }}
    svg.railroad-diagram text {{
        font-size: {text-size};
        text-anchor: middle;
        font-family: {font};
    }}
    svg.railroad-diagram text.label {{
        text-anchor:start;
    }}
    svg.railroad-diagram text.comment {{
        font-family: {font};
        font-size: {comment-size};
    }}
    svg.railroad-diagram rect{{
        stroke-width: {line-width};
        stroke: black;
        fill: {color};
    }}
    svg.railroad-diagram rect.group-box {{
        stroke: gray;
        stroke-dasharray: 10 5;
        fill: none;
    }}
    .terminal {{
        font-family: {font};
    }}
    svg.railroad-diagram g.altterminal rect {{
        fill: {altcolor}
    }}
'''

class UsfmRailRoad:
    def __init__(self) -> None:
        self.terminals: Dict[str, Any] = {}
        self.defines: Dict[str, "UsfmRailRoad.WrappedRailList"] = {}

    class WrappedRail:
        def __init__(self, content: Any, parent: Optional["UsfmRailRoad.WrappedRailList"]) -> None:
            self.rtype = content
            self.parent = parent
            self.properties: Dict[str, Any] = {}
        def asRail(self) -> Any:
            return self.rtype
        def getProperty(self, k: str, default: Any) -> Any:
            return self.properties.get(k, default)
        def __str__(self) -> str:
            return f"WrappedRail({self.rtype})"

    class WrappedRailList(list[Any]):
        name: str                   # set by attrib_start, elem_start
        attribs: Dict[str, int]     # set by XmlRailRoad.elem_start

        def __init__(self, rtype: Callable[..., Any], parent: Optional["UsfmRailRoad.WrappedRailList"], *args: Any, swap: bool = False,
                     forced: bool = False, **kw: Any) -> None:
            self.properties: Dict[str, Any] = {}
            self.rtype = rtype
            self.parent = parent
            self.args = list(args)
            self.swap = swap
            self.forced = forced
            self.kw = kw
            self.propmap: Dict[str, Any] = {}

        def asRail(self) -> Any:
            content: List[Any] = []
            for x in self:
                y = x.asRail()
                if y is not None:
                    content.append(y)
            if self.rtype == rr.Choice and self.kw.get('groupby', 0) > 0:
                s: List[Any] = []
                for i in range(0, len(content), self.kw['groupby']):
                    s.append(self.rtype(3 if len(content) - i > 3 else 0,
                                *content[i:i+self.kw['groupby']], **self.kw))
                return rr.HorizontalChoice(*s, **self.kw)  # type: ignore[no-untyped-call]  # railroad is untyped
            if self.swap:
                return self.rtype(*(content + list(self.args)), **self.kw) if len(content) else None
            else:
                return self.rtype(*(list(self.args) + content), **self.kw) if len(content) else None
        def getProperty(self, k: str, default: Any) -> Any:
            return self.properties.get(k, default)
        def __str__(self) -> str:
            return f"WrappedRailList({self.rtype}{self.args})[" + ", ".join(str(x) for x in self) + "]"

    def output(self, top: "UsfmRailRoad.WrappedRailList", **kw: str) -> Any:
        defaults = {
            'font': 'DejaVu Sans',
            'text-size': '12px',
            'comment-size': '14px',
            'color': 'rgb(210, 255, 210)',
            'altcolor': 'rgb(251, 252, 207)',
            'line-width': '2'}
        defaults.update(kw)
        return rr.Diagram(top.asRail(), type='complex', css=CSS_STYLE.format(**defaults))  # type: ignore[no-untyped-call]  # railroad is untyped

    def attrib_start(self, parser: Any, e: et.Element, context: Optional["UsfmRailRoad.WrappedRailList"], name: str, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        res = self.append_seq(context, stacked=e.get("{}stacked".format(usfmns), "false") in ("true", "1"))
        res.name = name
        parser.push_element(res)
        return res

    def attrib_end(self, parser: Any, e: et.Element, context: Optional["UsfmRailRoad.WrappedRailList"], **kw: Any) -> Optional["UsfmRailRoad.WrappedRailList"]:
        parser.pop_element()
        return context

    def elem_start(self, parser: Any, e: et.Element, context: Optional["UsfmRailRoad.WrappedRailList"], name: str, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        res = self.append_seq(context, stacked=e.get("{}stacked".format(usfmns), "false") in ("true", "1"))
        res.name = name
        parser.push_element(res)
        return res

    def elem_end(self, parser: Any, e: et.Element, context: Optional["UsfmRailRoad.WrappedRailList"], **kw: Any) -> Optional["UsfmRailRoad.WrappedRailList"]:
        parser.pop_element()
        return context

    def append_type(self, context: Optional["UsfmRailRoad.WrappedRailList"], tclass: Callable[..., Any], *a: Any, swap: bool = False,
                    forced: bool = False, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        if context is not None and not forced \
                and (context.rtype == tclass or context.rtype == rr.Stack and tclass == rr.Sequence):
            return context
        else:
            res = self.WrappedRailList(tclass, context, *a, swap=swap, forced=forced, **kw)
            if context is not None:
                context.append(res)
            return res

    def append_seq(self, context: Optional["UsfmRailRoad.WrappedRailList"] = None, stacked: bool = False, forced: bool = False,
                   **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        return self.append_type(context, rr.Stack if stacked else rr.Sequence, forced=forced)

    def append_opt(self, context: Optional["UsfmRailRoad.WrappedRailList"] = None, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        return self.append_type(context, rr.Choice, 0, rr.Skip())  # type: ignore[no-untyped-call]  # railroad is untyped

    def append_or(self, context: Optional["UsfmRailRoad.WrappedRailList"] = None, groupby: int = 0, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        return self.append_type(context, rr.Choice, 0, groupby=groupby)

    def append_plus(self, context: Optional["UsfmRailRoad.WrappedRailList"] = None, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        assert context is not None
        bet = context.getProperty("between", None)
        if bet is not None:
            rep = rr.Terminal(bet)  # type: ignore[no-untyped-call]  # railroad is untyped
            res = self.append_type(context, rr.OneOrMore, rep, swap=True)
        else:
            res = self.append_type(context, rr.OneOrMore, swap=True)
        return res

    def append_star(self, context: Optional["UsfmRailRoad.WrappedRailList"] = None, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        assert context is not None
        res = self.WrappedRailList(rr.ZeroOrMore, context)   # returns Choice(OneOrMore)
        context.append(res)
        return res

    def append_group(self, index: int, context: Optional["UsfmRailRoad.WrappedRailList"] = None, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        assert context is not None
        label = chr(0x278A + index)
        res = self.WrappedRailList(rr.Group, context, label, swap=True)
        context.append(res)
        return res

    def append_interleave(self, context: Optional["UsfmRailRoad.WrappedRailList"] = None, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        def inter(repeat: Any, *items: Any) -> Any:
            return rr.OneOrMore(rr.MultipleChoice(0, "any", *items), repeat)  # type: ignore[no-untyped-call]  # railroad is untyped
        assert context is not None
        bet = context.getProperty("interleave_between", None)
        rep = rr.Terminal(bet) if bet is not None else None  # type: ignore[no-untyped-call]  # railroad is untyped
        res = self.WrappedRailList(inter, context, bet)
        context.append(res)
        return res

    def match(self, txt: str, context: "UsfmRailRoad.WrappedRailList", alt: Optional[str] = None, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        cls = {k: kw.get(k, None) for k in ('href',)}
        if alt is None or not len(alt):
            lcontext = context
        else:
            lcontext = self.append_or(context)
            lcontext.append(self.WrappedRail(rr.Terminal(alt, **cls), lcontext))  # type: ignore[no-untyped-call]  # railroad is untyped
            cls["cls"] = "altterminal"
        lcontext.append(self.WrappedRail(rr.Terminal(txt, **cls), lcontext))  # type: ignore[no-untyped-call]  # railroad is untyped
        return context

    def terminal(self, name: str,  context: "UsfmRailRoad.WrappedRailList", **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        context.append(self.WrappedRail(rr.NonTerminal(name), context))  # type: ignore[no-untyped-call]  # railroad is untyped
        return context

    def backref(self, index: int, context: Optional["UsfmRailRoad.WrappedRailList"] = None, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        assert context is not None
        context.append(self.WrappedRail(rr.Terminal("\u21D0 {}".format(chr(0x278A + index))), context))  # type: ignore[no-untyped-call]  # railroad is untyped
        return context

    def add_terminal(self, name: str, value: Any, context: Optional["UsfmRailRoad.WrappedRailList"], **kw: Any) -> None:
        self.terminals[name] = value

    def add_define(self, name: str, e: et.Element, context: Optional["UsfmRailRoad.WrappedRailList"] = None, box: bool = False, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        if box:
            assert context is not None
            bres = self.WrappedRailList(rr.Group, context, name, swap=True)
            context.append(bres)
            res = self.append_seq(context=bres)
        else:
            res = self.append_seq(context=context)
        self.defines[name] = res
        return res

    def ref(self, name: str, res: "UsfmRailRoad.WrappedRailList", **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        return self.terminal(name, res)

    def end_ref(self, e: et.Element, name: str, **kw: Any) -> None:
        pass


class XmlRailRoad(UsfmRailRoad):

    def elem_start(self, parser: Any, e: et.Element, context: Optional["UsfmRailRoad.WrappedRailList"], name: str, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        seq = self.append_type(context, rr.Sequence, forced=True)
        context = self.match(f"<{name}>", seq)
        res = self.append_type(seq, rr.Choice, 0, forced=True, noclose=1)
        res.attribs = {}
        return res

    def elem_end(self, parser: Any, e: et.Element, context: Optional["UsfmRailRoad.WrappedRailList"], **kw: Any) -> Optional["UsfmRailRoad.WrappedRailList"]:
        assert context is not None
        if context.args[0] == len(context):
            context.append(self.WrappedRail(rr.Skip(), context))  # type: ignore[no-untyped-call]  # railroad is untyped
        elif context.args[0] > len(context):
            print(f"{context} has index of {context.args[0]} but length of {len(context)}")
            context.args[0] = len(context) - 1
        return context

    def attrib_start(self, parser: Any, e: et.Element, context: Optional["UsfmRailRoad.WrappedRailList"], name: str, **kw: Any) -> "UsfmRailRoad.WrappedRailList":
        parent = context
        while parent is not None and parent.kw.get('noclose', 0) == 0:
            parent = parent.parent
        s = self.WrappedRailList(rr.Sequence, parent)
        n = self.WrappedRail(rr.Terminal(f"@{name}"), s)  # type: ignore[no-untyped-call]  # railroad is untyped
        s.append(n)
        if parent is None:
            assert context is not None
            context.append(s)
        elif getattr(parent, 'attribs', {}).get(name, None) is None:
            parent.insert(0, s)
            parent.args[0] += 1
            parent.attribs[name] = 1
        return s

    def attrib_end(self, parser: Any, e: et.Element, context: Optional["UsfmRailRoad.WrappedRailList"], **kw: Any) -> Optional["UsfmRailRoad.WrappedRailList"]:
        assert context is not None
        if context[-1].rtype in (rr.Choice, rr.HorizontalChoice):
            context[-1].kw['noclose'] = 7
        return context

