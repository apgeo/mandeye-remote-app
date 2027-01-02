"""What is on the stick, to look at: folders, texts and pictures. Never changes anything. All of this waits for the disk."""
import base64
import codecs
import os
import stat
from datetime import datetime, timezone

from .media import inside

AT_ONCE = 200  # entries in one answer; a long day has tens of thousands of files in one folder
TEXT = 64 * 1024
PICTURE = 8_000_000
PICTURES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}


def _place(root, path):
    """@return where it is, or None if it is not on the stick. A link counts as not there, wherever it leads"""
    try:
        return os.path.join(root, path) if path and inside(root, path) else None if path else os.path.realpath(root)
    except ValueError:  # a zero byte
        return None


def _entry(e):
    try:
        s = e.stat(follow_symlinks=False)
    except OSError:  # a damaged stick, or deleted just now
        s = None
    kind = "other" if s is None else "folder" if stat.S_ISDIR(s.st_mode) else "file" if stat.S_ISREG(s.st_mode) else "other"
    changed = datetime.fromtimestamp(s.st_mtime, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z") if s else None
    return {"name": e.name.encode(errors="replace").decode(), "kind": kind, "bytes": s.st_size if kind == "file" else None, "changed_at": changed}


def folder(root, path, begin=0):
    """Folders first, then by name. @return None if there is no such folder"""
    place = _place(root, path)
    if place is None:
        return None
    try:
        with os.scandir(place) as entries:
            found = sorted(entries, key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower(), e.name))
    except OSError:
        return None
    return {"path": path, "count": len(found), "from": begin, "entries": [_entry(e) for e in found[begin:begin + AT_ONCE]]}


def file(root, path):
    """The beginning of a text, a whole picture, or only what it is. @return None if there is no such file"""
    place = _place(root, path)
    if place is None:
        return None
    try:
        # NONBLOCK: opening something that is no file must not wait for ever
        with open(os.open(place, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            s = os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode):
                return None
            head = f.read(TEXT)
            out = {"path": path, "bytes": s.st_size, "kind": "other", "text": None, "picture": None, "complete": False}
            form = next((name for sign, name in PICTURES.items() if head.startswith(sign)), None)
            if form:
                if s.st_size > PICTURE:
                    return {**out, "kind": "picture"}
                data = head + f.read(PICTURE - len(head))
                return {**out, "kind": "picture", "picture": f"data:{form};base64,{base64.b64encode(data).decode()}", "complete": True}
    except OSError:
        return None
    if b"\0" in head:
        return out
    complete = len(head) >= s.st_size
    text = codecs.getincrementaldecoder("utf-8-sig")("replace").decode(head, complete)  # a letter that is cut in two is left out
    return {**out, "kind": "text", "text": text, "complete": complete}
