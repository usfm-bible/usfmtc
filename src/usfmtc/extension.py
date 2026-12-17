#!/usr/bin/env python3

import re
import xml.etree.ElementTree as et
from typing import IO, Any

categories = {
    "char":         "Char.char",
    "crossreference":   "CrossReference",
    "crossreferencechar":   "CrossReferenceChar.char",
    "footnote":     "Footnote",
    "footnotechar": "FootnoteChar.char",
    "header":       "Header.para",
    "internal":     "Internal",
    "introchar":    "IntroChar.char",
    "introduction": "Introduction.para",
    "list":         "List.para",
    "listchar":     "ListChar.char",
    "milestone":    "Milestone",
    "otherpara":    "OtherPara.para",
    "sectionpara":  "SectionPara.para",
    "title":        "Title.para",
    "versepara":    "VersePara.para",
}


class SFMFile:
    """ A Paratext stylesheet style file: markers, each with its fields (lowercase) """
    def __init__(self, fname: str | IO[str]) -> None:
        self.fname = fname
        self.markers: dict[str, dict[str, str]] = {}
        self.parse()

    def parse(self) -> None:
        if not isinstance(self.fname, str):
            self.parsefh(self.fname)
        else:
            with open(self.fname, encoding="utf-8") as inf:
                self.parsefh(inf)
    def parsefh(self, inf: IO[str]) -> None:
        curr: dict[str, str] = {}
        for l in inf.readlines():
            s = l.strip()
            s = re.sub(r'#.*$', '', s)
            if not s.startswith("\\"):
                continue
            b = s[1:].split(None, 1)
            b = self.preproc(b)
            mk = b[0].lower()
            if mk == "marker":
                curr = {}
                self.markers[b[1]] = curr
            else:
                curr[mk] = b[1]

    def preproc(self, b: list[str]) -> list[str]:
        return b

relaxns = "{http://relaxng.org/ns/structure/1.0}"

class Extensions(SFMFile):
    def preproc(self, b: list[str]) -> list[str]:
        if b[0].lower() == "category":
            b[1] = b[1].lower()
        return b

    def applyto(self, rdoc: et.ElementTree, factory: Any = et) -> bool:
        """ Adds the markers to the style enumerations of the grammar rdoc. factory makes
            the new elements: xml.etree.ElementTree or a module like it. Returns whether
            anything was added """
        res = False     # nothing added
        allcats = set([x.get('category', "").split()[0] for x in self.markers.values()])
        for a in allcats:
            if a not in categories:
                continue
            ms = [k for k, v in self.markers.items() if a in v.get('category', "").split()]
            enum = categories[a]+".style.enum"
            e = rdoc.find('./{0}define[@name="{1}"]/{0}choice'.format(relaxns, enum))
            if e is None:
                raise ValueError(f"The grammar has no {enum} for category {a}")
            allmks = set([v.text for v in e.findall(f'./{relaxns}value')])
            added = False
            for m in ms:
                if m in allmks:
                    continue
                else:
                    v = factory.Element(f'{relaxns}value')
                    v.text = m
                    e.insert(0, v)
                    added = True
            res = res or added
        return res
