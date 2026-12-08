"""The SharePoint snapshot (``acquire.sharepoint``).

A fake Graph stands in for the network: the tests hold that a file is found
by name, that two of one name is a refusal, that only reads are sent, and
the once-a-day rule.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from sbh_data_bank.acquire import (
    DueOnly,
    RemoteFile,
    SharePointError,
    SharePointFiles,
    SharePointSettings,
    due,
    mirror_name,
    snapshot_name,
    sync,
)

NIGHT = datetime(2026, 12, 8, 7, 30, tzinfo=UTC)
SETTINGS = SharePointSettings(site="t.sharepoint.com:/sites/S", files=("Log.xlsx",))


class FakeGraph:
    def __init__(self, items: list[dict], *, etag: str = "v1", folders: dict | None = None):
        self.items = items
        self.etag = etag
        self.folders = folders or {}
        self.urls: list[str] = []

    def get_json(self, url: str) -> dict:
        self.urls.append(url)
        if "/sites/t.sharepoint.com" in url:
            return {"id": "site-1"}
        if url.endswith("/drives?$select=id,name"):
            return {"value": [{"id": "d1", "name": "Documents"}]}
        assert "/search" not in url  # not served under Sites.Selected
        if "/root/children" in url:
            return {"value": self.items}
        if url.startswith("https://graph.microsoft.com/next/"):
            return {"value": self.folders[url]}
        if "/children" in url:
            folder = url.split("/items/")[1].split("/")[0]
            content = self.folders.get(folder, [])
            if isinstance(content, dict):
                return content
            return {"value": content}
        return {"@microsoft.graph.downloadUrl": "https://download.example/bytes"}

    def get_bytes(self, url: str) -> bytes:
        self.urls.append(url)
        return b"workbook"


def _item(name: str = "Log.xlsx", etag: str = "v1") -> dict:
    return {
        "id": "i1",
        "name": name,
        "eTag": etag,
        "size": 8,
        "lastModifiedDateTime": "2026-12-07T23:10:00Z",
        "file": {},
    }


def _site(graph: FakeGraph, now: datetime = NIGHT) -> SharePointFiles:
    return SharePointFiles(
        SETTINGS, get_json=graph.get_json, get_bytes=graph.get_bytes, now=lambda: now
    )


class TestSettings:
    def test_no_site_means_no_sharepoint(self, monkeypatch):
        monkeypatch.delenv("SBH_SHAREPOINT_SITE", raising=False)
        assert SharePointSettings.from_env() is None

    def test_a_site_needs_its_file_names(self, monkeypatch):
        monkeypatch.setenv("SBH_SHAREPOINT_SITE", "t.sharepoint.com:/sites/S")
        monkeypatch.delenv("SBH_SHAREPOINT_FILES", raising=False)
        with pytest.raises(ValueError, match="SBH_SHAREPOINT_FILES"):
            SharePointSettings.from_env()

    def test_files_are_split_on_semicolons(self, monkeypatch):
        monkeypatch.setenv("SBH_SHAREPOINT_SITE", "t.sharepoint.com:/sites/S")
        monkeypatch.setenv("SBH_SHAREPOINT_FILES", "2026 - Logistics.xlsx; Other.xlsx")
        monkeypatch.delenv("SBH_SHAREPOINT_AFTER_UTC", raising=False)
        settings = SharePointSettings.from_env()
        assert settings.files == ("2026 - Logistics.xlsx", "Other.xlsx")
        assert settings.after_hour_utc == 6


class TestListing:
    def test_a_file_is_named_for_the_day_it_is_copied(self):
        listed = _site(FakeGraph([_item()])).list_files()
        assert [r.name for r in listed] == ["12082026/Log.xlsx"]
        assert listed[0].etag == "v1" and listed[0].size == 8

    def test_a_folder_or_another_name_is_not_the_file(self):
        graph = FakeGraph([_item(), _item("Log.xlsx - copy.xlsx"), {**_item(), "file": None}])
        del graph.items[2]["file"]
        assert len(_site(graph).list_files()) == 1

    def test_two_files_of_one_name_is_a_refusal(self):
        with pytest.raises(SharePointError, match="2 places"):
            _site(FakeGraph([_item(), _item()])).list_files()

    def test_a_file_that_is_not_there_is_a_refusal(self):
        with pytest.raises(SharePointError, match="0 places"):
            _site(FakeGraph([])).list_files()

    def test_the_file_is_found_in_a_folder_of_a_folder(self):
        """Graph's search answered 500 to the job on every pass of
        2026-12-08; the libraries are walked instead, every page."""
        nxt = "https://graph.microsoft.com/next/2"
        folders = {
            "f1": [{"id": "f2", "name": "Logistics", "folder": {"childCount": 3}}],
            "f2": {"value": [_item("Other.xlsx")], "@odata.nextLink": nxt},
            nxt: [_item()],
        }
        top = [
            {"id": "f1", "name": "General", "folder": {"childCount": 1}},
            {"id": "f0", "name": "Empty", "folder": {"childCount": 0}},
        ]
        graph = FakeGraph(top, folders=folders)
        assert [r.name for r in _site(graph).list_files()] == ["12082026/Log.xlsx"]
        assert not any("/items/f0/" in url for url in graph.urls)

    def test_the_site_is_never_written(self, tmp_path: Path):
        with pytest.raises(SharePointError, match="read-only"):
            _site(FakeGraph([_item()])).upload("x", tmp_path / "x")


class TestDue:
    REMOTE = RemoteFile("12082026/Log.xlsx", 8, "v2", NIGHT)

    def test_nothing_before_the_hour(self):
        early = NIGHT.replace(hour=3)
        assert due([self.REMOTE], [], now=early, after_hour_utc=6) == []

    def test_a_changed_file_is_due_once_the_hour_has_passed(self):
        seen = [("12072026/Log.xlsx", "v1")]
        assert due([self.REMOTE], seen, now=NIGHT, after_hour_utc=6) == [self.REMOTE]

    def test_one_copy_a_day_however_often_the_file_changes(self):
        seen = [("12082026/Log.xlsx", "v1")]
        assert due([self.REMOTE], seen, now=NIGHT, after_hour_utc=6) == []

    def test_a_file_nobody_touched_is_not_copied_again(self):
        seen = [("12072026/Log.xlsx", "v2")]
        assert due([self.REMOTE], seen, now=NIGHT, after_hour_utc=6) == []

    def test_another_file_with_the_same_version_text_does_not_hide_it(self):
        seen = [("12072026/Other.xlsx", "v2")]
        assert due([self.REMOTE], seen, now=NIGHT, after_hour_utc=6) == [self.REMOTE]


class TestSnapshot:
    def test_the_copy_lands_under_the_mirror_in_a_dated_folder(self, tmp_path: Path):
        graph = FakeGraph([_item()])
        source = DueOnly(_site(graph), [], after_hour_utc=6, now=lambda: NIGHT)
        fetched = sync(source, tmp_path, [], under=mirror_name("sharepoint", ""))
        assert len(fetched) == 1
        target = tmp_path / "mirror" / "sharepoint" / "12082026" / "Log.xlsx"
        assert fetched[0].local_path == target and target.read_bytes() == b"workbook"
        # the bytes come from the address Graph hands out, asked for last
        assert graph.urls[-1] == "https://download.example/bytes"

    def test_before_the_hour_graph_is_not_even_asked(self, tmp_path: Path):
        graph = FakeGraph([_item()])
        early = NIGHT.replace(hour=2)
        source = DueOnly(_site(graph, early), [], after_hour_utc=6, now=lambda: early)
        assert sync(source, tmp_path, []) == [] and graph.urls == []

    def test_the_name_is_the_day_and_the_file(self):
        assert snapshot_name("Log.xlsx", NIGHT) == "12082026/Log.xlsx"


class TestAfterTheFirstDay:
    def test_once_today_s_copy_is_taken_graph_is_not_asked_again(self):
        from sbh_data_bank.acquire.sharepoint import DueOnly

        graph = FakeGraph([_item()])
        seen = {("12082026/Log.xlsx", "v1")}
        only = DueOnly(_site(graph), seen, after_hour_utc=6, now=lambda: NIGHT)
        assert only.list_files() == [] and graph.urls == []

    def test_a_refusal_says_which_request_and_graph_s_code(self):
        from sbh_data_bank.acquire.sharepoint import GRAPH, _graph_error

        body = b'{"error": {"code": "generalException", "message": "x"}}'
        url = f"{GRAPH}/drives/d1/root/search(q='a')?$select=id"
        assert _graph_error(url, 500, body) == (
            "Graph answered 500 (generalException) to the search request"
        )
        assert "children request" in _graph_error(f"{GRAPH}/drives/d1/root/children", 403, b"")
        assert "site request" in _graph_error(f"{GRAPH}/sites/t.sharepoint.com:/sites/S", 404, b"")
