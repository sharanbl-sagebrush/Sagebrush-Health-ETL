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
"""

from __future__ import annotations

import json
import os
import urllib.parse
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

    def _find(self, file_name: str) -> dict[str, Any]:
        site = self._get_json(f"{GRAPH}/sites/{self._settings.site}?$select=id")
        drives = self._get_json(f"{GRAPH}/sites/{site['id']}/drives?$select=id,name")
        query = urllib.parse.quote(file_name.replace("'", "''"))
        found = []
        for drive in drives.get("value", []):
            url = f"{GRAPH}/drives/{drive['id']}/root/search(q='{query}')"
            hits = self._get_json(url + "?$select=id,name,eTag,size,lastModifiedDateTime,file")
            for item in hits.get("value", []):
                if "file" in item and item.get("name", "").lower() == file_name.lower():
                    found.append((drive["id"], item))
        if len(found) != 1:
            raise SharePointError(
                f"{file_name!r} is in {len(found)} places on {self._settings.site}; "
                "exactly one is needed"
            )
        drive_id, item = found[0]
        return {**item, "drive_id": drive_id}

    def list_files(self) -> list[RemoteFile]:
        now = self._now()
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
        return due(self._site.list_files(), self._seen, now=now, after_hour_utc=self._after)

    def download(self, name: str, target: Path) -> None:
        self._site.download(name, target)

    def upload(self, name: str, source: Path) -> None:
        self._site.upload(name, source)


def open_sharepoint(settings: SharePointSettings) -> SharePointFiles:
    """The site over HTTPS as the job's own identity (``az login`` on a
    developer machine). The identity library is imported here so nothing
    else in the package needs it installed."""
    from azure.identity import DefaultAzureCredential

    credential = DefaultAzureCredential()

    def get_json(url: str) -> dict[str, Any]:
        token = credential.get_token(GRAPH_SCOPE).token
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})  # noqa: S310
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
            return json.loads(response.read())

    def get_bytes(url: str) -> bytes:
        if not url.startswith("https://"):
            raise SharePointError("a download address that is not https")
        with urllib.request.urlopen(url, timeout=300) as response:  # noqa: S310
            return response.read()

    return SharePointFiles(settings, get_json=get_json, get_bytes=get_bytes)
