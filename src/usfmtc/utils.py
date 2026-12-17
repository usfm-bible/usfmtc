
import os
import logging
import traceback
import xml.etree.ElementTree as et
from typing import IO, Any, overload

logger = logging.getLogger(__name__)

@overload
def readsrc(src: str | IO[str], errors: str = ...) -> str: ...
@overload
def readsrc(src: IO[bytes], errors: str = ...) -> bytes: ...
@overload
def readsrc(src: et.ElementTree, errors: str = ...) -> et.ElementTree: ...
def readsrc(src: Any, errors: str = "replace") -> Any:
    """ The text of src: a file object, a file path, or the text itself. A parsed xml
        document is returned as it is. Raises FileNotFoundError if src is none of these. """
    if hasattr(src, "read"):
        return src.read()
    elif not isinstance(src, str):      # we're a parsed xml doc
        return src
    elif os.path.exists(src):
        with open(src, encoding="utf-8", errors=errors) as inf:
            data = inf.read()
        return data
    elif "\n" in src or len(src) > 127:
        return src
    else:
        raise FileNotFoundError

def getSrcName(src: object) -> str:
    """ The file name src was read from, if any """
    if hasattr(src, "name"):
        return str(src.name)
    elif not isinstance(src, str):
        return ""
    elif os.path.isfile(src):
        return src
    else:
        return ""

def get_trace() -> list[str]:
    return traceback.format_stack()
