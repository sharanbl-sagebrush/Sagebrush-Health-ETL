"""A live workbook on SharePoint, read as one snapshot a day.

The logistics team's order log (``specs/logistics.buybill.orders.yaml``) is a
workbook people type into all day on the 340B Compliance SharePoint site.
Nobody downloads it for us (developer, 2026-12-07: "can we pull the data
from the sharepoint directly ... since it is a live excel sheet"). So the
acquire step asks Microsoft Graph for the file and takes a copy, and the
copy then goes the way of every other delivery: into our own container,
into the landing root under a dated folder, and through the engine.

Read-only, by construction and by grant. The step sends ``GET`` requests
and nothing else; it never opens the workbook for editing, so it holds no
lock and shows as no editor. The job's identity holds the Graph application
permission ``Sites.Selected`` and the role ``read`` on that one site
(granted by the developer, 2026-12-07), which lets it read that site's
files and write nothing anywhere.

One snapshot a day. The file's version changes with every keystroke, and a
copy per version would be hundreds a day, most of them caught mid-entry. A
file is therefore due only when

* the hour (UTC) has passed ``SBH_SHAREPOINT_AFTER_UTC`` (default 6, which
  is evening in Nevada and night on the east coast: nobody is typing),
* no copy of it has been taken yet today, and
* it has changed since the last copy.

The copy is named ``MMDDYYYY/<file name>`` for the day it was taken, and
kept under ``mirror/sharepoint/`` in our container and in the landing root;
the dated folder is what gives the delivery its as-of (D5).

Settings: ``SBH_SHAREPOINT_SITE`` is the site as Graph addresses it
(``<tenant>.sharepoint.com:/sites/<name>``) and ``SBH_SHAREPOINT_FILES``
the file names to take, separated by ``;``. A file is found by its name
anywhere in the site's document libraries, so moving it to another folder
changes nothing; two files of one name is a refusal, never a guess.

The libraries are walked folder by folder. Graph's search was the first
way and failed with HTTP 500 on every pass of 2026-12-08: search is not
served to an application that holds ``Sites.Selected``, while listing a
folder is. Once every file has its copy for the day, Graph is not asked
again until the next.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sbh_data_bank.acquire.blob import RemoteFile

__all__ = [
    "SHAREPOINT_ACCOUNT",
    "DueOnly",
    "SharePointError",
    "SharePointFiles",
    "SharePointSettings",
    "due",
    "open_sharepoint",
    "snapshot_name",
]

GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_SCOPE = "https://graph.microsoft.com/.default"

_ITEM_FIELDS = "id,name,eTag,size,lastModifiedDateTime,file,folder"
#: A site walk that needs more requests than this is refused: the site is
#: not the few libraries this was written for, and the file needs a path.
MAX_WALK_REQUESTS = 2000

#: What ``meta.blob.account`` holds for a file read from SharePoint, and the
#: folder of the copies under ``mirror/``.
SHAREPOINT_ACCOUNT = "sharepoint"


class SharePointError(RuntimeError):
    """The site or a file could not be resolved to exactly one thing."""


def snapshot_name(file_name: str, day: datetime) -> str:
    """The name of the copy of ``file_name`` taken on ``day``."""
    return f"{day:%m%d%Y}/{file_name}"


@dataclass(frozen=True)
class SharePointSettings:
    """``SBH_SHAREPOINT_SITE``, ``SBH_SHAREPOINT_FILES`` and, optionally,
    ``SBH_SHAREPOINT_AFTER_UTC``."""

    site: str
    files: tuple[str, ...]
    after_hour_utc: int = 6

    def describe(self) -> str:
        return f"{', '.join(self.files)} on {self.site} via Microsoft Graph, read-only"

    @classmethod
    def from_env(cls) -> SharePointSettings | None:
        """``None`` when no site is set: the step then reads no SharePoint."""
        site = (os.environ.get("SBH_SHAREPOINT_SITE") or "").strip()
        if not site:
            return None
        raw = os.environ.get("SBH_SHAREPOINT_FILES", "")
        files = tuple(f.strip() for f in raw.split(";") if f.strip())
        if not files:
            raise ValueError(
                "SBH_SHAREPOINT_SITE needs SBH_SHAREPOINT_FILES (the file names to "
                "take, separated by ';')"
            )
        hour = int(os.environ.get("SBH_SHAREPOINT_AFTER_UTC") or 6)
        if not 0 <= hour <= 23:
            raise ValueError("SBH_SHAREPOINT_AFTER_UTC is an hour, 0 to 23")
        return cls(site=site, files=files, after_hour_utc=hour)


def due(
    remotes: Iterable[RemoteFile],
    seen: Iterable[tuple[str, str]],
    *,
    now: datetime,
    after_hour_utc: int,
) -> list[RemoteFile]:
    """The snapshots to take on this pass: none before the hour, and then
    each file once a day, and only when it changed since its last copy."""
    if now.hour < after_hour_utc:
        return []
    known = set(seen)
    names = {name for name, _etag in known}
    wanted = []
    for remote in remotes:
        file_name = remote.name.rsplit("/", 1)[-1]
        if remote.name in names:
            continue
        if any(
            etag == remote.etag and name.rsplit("/", 1)[-1] == file_name for name, etag in known
        ):
            continue
        wanted.append(remote)
    return wanted


class SharePointFiles:
    """The configured files of one site, as the acquire step's ``Container``:
    a listing and a download. ``get_json`` and ``get_bytes`` are the two ways
    it touches the network, injectable so the logic is tested without one;
    both only ever read."""

    def __init__(
        self,
        settings: SharePointSettings,
        *,
        get_json: Callable[[str], dict[str, Any]],
        get_bytes: Callable[[str], bytes],
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._settings = settings
        self._get_json = get_json
        self._get_bytes = get_bytes
        self._now = now
        self._items: dict[str, tuple[str, str]] = {}
        self._walked: dict[str, list[dict[str, Any]]] = {}

    def _find(self, file_name: str) -> dict[str, Any]:
        site = self._get_json(f"{GRAPH}/sites/{self._settings.site}?$select=id")
        drives = self._get_json(f"{GRAPH}/sites/{site['id']}/drives?$select=id,name")
        found = []
        for drive in drives.get("value", []):
            for item in self._walk(drive["id"]):
                if item.get("name", "").lower() == file_name.lower():
                    found.append((drive["id"], item))
        if len(found) != 1:
            raise SharePointError(
                f"{file_name!r} is in {len(found)} places on {self._settings.site}; "
                "exactly one is needed"
            )
        drive_id, item = found[0]
        return {**item, "drive_id": drive_id}

    def _walk(self, drive_id: str) -> list[dict[str, Any]]:
        """Every file of one library, folder by folder, each page of each
        folder. Kept per pass, so several file names cost one walk."""
        if drive_id in self._walked:
            return self._walked[drive_id]
        select = f"?$select={_ITEM_FIELDS}&$top=200"
        todo = [f"{GRAPH}/drives/{drive_id}/root/children{select}"]
        files: list[dict[str, Any]] = []
        requests = 0
        while todo:
            url = todo.pop()
            requests += 1
            if requests > MAX_WALK_REQUESTS:
                raise SharePointError(
                    f"{self._settings.site} takes more than {MAX_WALK_REQUESTS} requests to walk"
                )
            page = self._get_json(url)
            if page.get("@odata.nextLink"):
                todo.append(page["@odata.nextLink"])
            for item in page.get("value", []):
                if "file" in item:
                    files.append(item)
                elif "folder" in item and (item["folder"] or {}).get("childCount", 1):
                    todo.append(f"{GRAPH}/drives/{drive_id}/items/{item['id']}/children{select}")
        self._walked[drive_id] = files
        return files

    @property
    def file_names(self) -> tuple[str, ...]:
        return self._settings.files

    def list_files(self) -> list[RemoteFile]:
        now = self._now()
        self._walked = {}
        listed = []
        for file_name in self._settings.files:
            item = self._find(file_name)
            name = snapshot_name(file_name, now)
            self._items[name] = (item["drive_id"], item["id"])
            modified = datetime.fromisoformat(item["lastModifiedDateTime"].replace("Z", "+00:00"))
            listed.append(RemoteFile(name, int(item.get("size") or 0), str(item["eTag"]), modified))
        return listed

    def download(self, name: str, target: Path) -> None:
        drive_id, item_id = self._items[name]
        # The item, asked for whole, carries a short-lived address of its
        # bytes that needs no token; the token is never sent to that host.
        item = self._get_json(f"{GRAPH}/drives/{drive_id}/items/{item_id}")
        data = self._get_bytes(item["@microsoft.graph.downloadUrl"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def upload(self, name: str, source: Path) -> None:
        raise SharePointError("the SharePoint site is read-only to this step")


class DueOnly:
    """A site's files narrowed to the snapshots due on this pass (``due``),
    so the step's ``sync`` fetches those and no others."""

    def __init__(
        self,
        site: SharePointFiles,
        seen: Iterable[tuple[str, str]],
        *,
        after_hour_utc: int,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._site = site
        self._seen = set(seen)
        self._after = after_hour_utc
        self._now = now

    def list_files(self) -> list[RemoteFile]:
        now = self._now()
        if now.hour < self._after:
            return []
        taken = {name for name, _etag in self._seen}
        if all(snapshot_name(f, now) in taken for f in self._site.file_names):
            return []
        return due(self._site.list_files(), self._seen, now=now, after_hour_utc=self._after)

    def download(self, name: str, target: Path) -> None:
        self._site.download(name, target)

    def upload(self, name: str, source: Path) -> None:
        self._site.upload(name, source)


def _graph_error(url: str, status: int, body: bytes) -> str:
    """What Graph refused, without the ids: the kind of request, the HTTP
    status and Graph's own error code. A bare ``HTTP Error 500`` said nothing
    about which of four requests failed (2026-12-08)."""
    path = url.split("?", 1)[0].removeprefix(GRAPH)
    kind = "search" if "/search(" in path else path.rstrip("/").rsplit("/", 1)[-1]
    if path.startswith("/sites/") and path.count("/") <= 4 and kind != "drives":
        kind = "site"
    try:
        code = (json.loads(body).get("error") or {}).get("code")
    except ValueError:
        code = None
    return f"Graph answered {status} ({code or 'no error code'}) to the {kind} request"


def open_sharepoint(settings: SharePointSettings) -> SharePointFiles:
    """The site over HTTPS as the job's own identity (``az login`` on a
    developer machine). The identity library is imported here so nothing
    else in the package needs it installed."""
    from azure.identity import DefaultAzureCredential

    credential = DefaultAzureCredential()

    def get_json(url: str) -> dict[str, Any]:
        token = credential.get_token(GRAPH_SCOPE).token
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            raise SharePointError(_graph_error(url, exc.code, exc.read())) from exc

    def get_bytes(url: str) -> bytes:
        if not url.startswith("https://"):
            raise SharePointError("a download address that is not https")
        with urllib.request.urlopen(url, timeout=300) as response:  # noqa: S310
            return response.read()

    return SharePointFiles(settings, get_json=get_json, get_bytes=get_bytes)
