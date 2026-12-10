"""Where CVs come from. `Source` is the extension point: a OneDrive/SharePoint source later
implements the same three methods; nothing else in intake changes."""
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol

from sieve.config import get_settings
from sieve.intake.formats import listing_kind


class SourceError(ValueError):
    """Bad folder / unreadable source; message is safe to show to the recruiter."""


@dataclass(frozen=True)
class SourceFile:
    ref: str    # stable id inside the source (relative path for a local folder)
    name: str
    size: int


class Source(Protocol):
    """The whole contract. A source only has to enumerate files under a folder (recursively) and hand back bytes;
    what a file *is* and how to read it is decided elsewhere (formats.py), the same for every source."""

    def folders(self) -> list[dict]: ...                 # suggestions: [{"path", "name", "files"}]
    def walk(self, folder: str) -> list[SourceFile]: ...  # every file under `folder`, any depth, stable order
    def read(self, f: SourceFile) -> bytes: ...


def files_of(source: Source, folder: str) -> list[SourceFile]:
    """The files worth reading (anything not clearly a non-CV), found by walking the whole tree."""
    return [f for f in source.walk(folder) if listing_kind(f.name) != "ignored"]


def skipped_of(source: Source, folder: str) -> dict[str, int]:
    """What was left out and why it is not read, e.g. {".xlsx": 2}."""
    out: dict[str, int] = {}
    for f in source.walk(folder):
        if listing_kind(f.name) == "ignored" and not f.name.startswith((".", "~$")):
            ext = PurePosixPath(f.name).suffix.lower() or f.name
            out[ext] = out.get(ext, 0) + 1
    return out


class LocalSource:
    """A folder tree on disk (a compose volume), read-only."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def _path(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if p != self.root and self.root not in p.parents:
            raise SourceError("That folder is outside the CV source.")
        return p

    def _count(self, d: Path) -> int:
        return sum(1 for f in d.rglob("*") if f.is_file() and listing_kind(f.name) != "ignored")

    def folders(self) -> list[dict]:
        if not self.root.is_dir():
            raise SourceError("The CV source folder is not mounted.")
        out = [{"path": "", "name": "All CVs (top folder)", "files": self._count(self.root)}]
        for d in sorted(self.root.rglob("*")):
            if d.is_dir() and len(d.relative_to(self.root).parts) <= 3 and not d.name.startswith("."):
                out.append({"path": str(d.relative_to(self.root)), "name": str(d.relative_to(self.root)),
                            "files": self._count(d)})
        return out

    def walk(self, folder: str) -> list[SourceFile]:
        d = self._path(folder)
        if d.is_file():                                        # a pasted path to one file
            return [SourceFile(str(d.relative_to(self.root)), d.name, d.stat().st_size)]
        if not d.is_dir():
            raise SourceError("Folder not found. Check the path and that it is inside the mounted CV folder.")
        found = []
        for f in sorted(d.rglob("*"), key=lambda x: str(x).casefold()):
            if not f.is_file() or any(part.startswith(".") for part in f.relative_to(d).parts):
                continue
            try:
                f.resolve().relative_to(self.root)             # a symlink must not lead out of the mount
            except ValueError:
                continue
            found.append(SourceFile(str(f.relative_to(self.root)), f.name, f.stat().st_size))
        return found

    def read(self, f: SourceFile) -> bytes:
        return self._path(f.ref).read_bytes()


NOT_CONNECTED = ("OneDrive is not connected yet. Paste a local path for now; OneDrive and SharePoint links "
                 "will work here once the OneDrive source is added.")
ONEDRIVE_HOSTS = ("onedrive.live.com", "1drv.ms", "sharepoint.com", "onedrive.com")


class OneDriveSource:
    """Seam for OneDrive / SharePoint (Microsoft Graph, read-only). Same three methods as LocalSource, so
    adding it changes this class only."""

    def __init__(self, link: str):
        self.link = link

    def folders(self) -> list[dict]:
        raise SourceError(NOT_CONNECTED)

    def walk(self, folder: str) -> list[SourceFile]:
        raise SourceError(NOT_CONNECTED)

    def read(self, f: SourceFile) -> bytes:
        raise SourceError(NOT_CONNECTED)


def resolve(address: str) -> tuple[Source, str, str]:
    """Turns whatever was pasted into (source, folder inside that source, kind).

    Accepts: a OneDrive/SharePoint link, a path on the host that is inside the mounted CV folder, a path
    inside the container (/sources/...), or a path relative to the CV folder. Empty means the top folder."""
    cfg = get_settings()
    a = (address or "").strip().strip("\"'")
    low = a.lower()
    if low.startswith("onedrive:"):
        return OneDriveSource(a), "", "onedrive"
    if low.startswith(("http://", "https://")):
        host = re.sub(r"^https?://", "", low).split("/", 1)[0]
        if not host.endswith(ONEDRIVE_HOSTS):
            raise SourceError("That link is not a OneDrive or SharePoint link.")
        return OneDriveSource(a), "", "onedrive"
    if low.startswith("file://"):
        a = a[7:]
    host_dir, root = cfg.source_host_dir.rstrip("/"), cfg.source_root.rstrip("/")
    for base in (host_dir, root):
        if base and (a == base or a.startswith(base + "/")):
            return LocalSource(root), a[len(base):].strip("/"), "local"
    if a.startswith(("/", "~")) or re.match(r"^[A-Za-z]:[\\/]", a):
        raise SourceError(f"That path is outside the CV folder Sieve can read ({host_dir or root}). To read another "
                          "folder, set CV_SOURCE_DIR in .env to it and restart.")
    return LocalSource(root), a.strip("/"), "local"


def describe(address: str) -> dict:
    """What the address bar shows while typing: ok/files/error, never an exception."""
    try:
        source, folder, kind = resolve(address)
        files = files_of(source, folder)
        return {"ok": bool(files), "kind": kind, "folder": folder, "files": len(files),
                "folders": len({PurePosixPath(f.ref).parent.as_posix() for f in files}),
                "skipped": skipped_of(source, folder), "sample": [f.name for f in files[:3]],
                "error": None if files else "No readable CV files found there."}
    except SourceError as e:
        return {"ok": False, "kind": None, "folder": None, "files": 0, "folders": 0, "skipped": {}, "sample": [],
                "error": str(e)}


def get_source() -> Source:
    return LocalSource(get_settings().source_root)   # top of the mounted CV folder (suggestions)
