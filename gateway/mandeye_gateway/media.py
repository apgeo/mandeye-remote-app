"""Pictures and voice notes of the marks: one file each, in the folder of the notes, never in that of a recording."""
import contextlib
import os
import re

NAME = re.compile(r"[A-Za-z0-9-]{1,60}\.(jpg|m4a)")  # chosen by the phone, so that sending again changes nothing
TYPE = {"jpg": "picture", "m4a": "voice"}


def entry(path, size):
    name = os.path.basename(path)
    return {"name": name, "type": TYPE[name.rsplit(".", 1)[1]], "path": path, "bytes": size}


def looks_right(name, head):
    """Is it what its name says? A browser will be asked to show it."""
    return head[:3] == b"\xff\xd8\xff" if name.endswith(".jpg") else head[4:8] == b"ftyp"


def inside(root, path):
    """Is it really there? Names come from a file on the stick, and a link could lead anywhere on the computer."""
    root = os.path.realpath(root)
    return not os.path.isabs(path) and os.path.realpath(os.path.join(root, path)) == os.path.join(root, path)


def ours(root, folder, path):
    return path.startswith(folder + "/") and bool(NAME.fullmatch(os.path.basename(path))) and inside(root, path)


class Incoming:
    """A file that is just arriving. It gets its name only when it is complete. All of this waits for the disk."""

    def __init__(self, root, path):
        if not inside(root, path) or not inside(root, path + ".new"):
            raise OSError(f"{path} leads elsewhere")
        self.path = os.path.join(root, path)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.file = open(os.open(self.path + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644), "wb")

    def write(self, piece):
        self.file.write(piece)

    def finish(self):
        self.file.flush()
        os.fsync(self.file.fileno())
        self.file.close()
        os.replace(self.path + ".new", self.path)
        with contextlib.suppress(OSError):  # not every file system can do this for a folder
            folder = os.open(os.path.dirname(self.path), os.O_RDONLY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)

    def drop(self):
        """After finish() there is nothing left to do."""
        if self.file.closed:
            return
        with contextlib.suppress(OSError):
            self.file.close()
        with contextlib.suppress(OSError):
            os.unlink(self.path + ".new")
