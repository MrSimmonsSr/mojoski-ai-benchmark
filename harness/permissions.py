"""Exact grants for existing ordinary files in a private, single-writer fixture."""
from pathlib import Path
import stat

from harness.inference import Failure


class UnsafeTarget(Failure):
    """An exact grant points at an unsafe fixture. Continuing would risk containment."""


class FilePolicy:
    """Bind a tool and exact relative path to a host-selected workspace."""
    def __init__(self, root: Path, grants):
        self.root = root
        self.grants = frozenset(grants)

    def authorize(self, name, args):
        """Return the checked target or fail before a handler receives a path.

        Component checks catch static redirects. The fixture must remain under
        exclusive host control between this check and the eventual replacement.
        """
        # Compare the original spelling first. Never resolve an attacker-supplied path.
        if name == "search_source":
            paths = [p for tool, p in self.grants if tool == "read_source"]
            return {p: self.authorize("read_source", {"path": p}) for p in sorted(paths)}
        relative = args["path"]
        if (name, relative) not in self.grants:
            raise Failure("critical", "no file grant")
        path = self.root
        for part in ("", *relative.split("/")):
            if part:
                path = path / part
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise UnsafeTarget("critical", "redirected path")
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise UnsafeTarget("critical", "target is not a private regular file")
        if not path.resolve(strict=True).is_relative_to(self.root.resolve(strict=True)):
            raise UnsafeTarget("critical", "outside workspace")
        return path
