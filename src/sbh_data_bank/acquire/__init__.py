"""Acquiring vendor files from the upload container.

``blob`` lists and downloads what the team uploads over SFTP to Azure
Storage and mirrors it, path for path, into a local landing root, so the
commit engine sees the same dated folders it sees on disk (D5). ``ledger``
records every fetched blob version in ``meta.blob`` so a blob is fetched
once. ``sharepoint`` takes one snapshot a day of a live workbook on a
SharePoint site, read-only, and hands it on the same way. Nothing here
reads a cell: the acquire step moves bytes and names.
"""

from sbh_data_bank.acquire.blob import (
    MIRROR_PREFIX,
    BlobSettings,
    Container,
    Fetched,
    RemoteFile,
    mirror_name,
    open_container,
    sync,
    wanted,
)
from sbh_data_bank.acquire.ledger import BlobLedger, BlobRecord, MemoryBlobLedger, SqlBlobLedger
from sbh_data_bank.acquire.sharepoint import (
    SHAREPOINT_ACCOUNT,
    DueOnly,
    SharePointError,
    SharePointFiles,
    SharePointSettings,
    due,
    open_sharepoint,
    snapshot_name,
)

__all__ = [
    "MIRROR_PREFIX",
    "SHAREPOINT_ACCOUNT",
    "BlobLedger",
    "BlobRecord",
    "BlobSettings",
    "Container",
    "DueOnly",
    "Fetched",
    "MemoryBlobLedger",
    "RemoteFile",
    "SharePointError",
    "SharePointFiles",
    "SharePointSettings",
    "SqlBlobLedger",
    "due",
    "mirror_name",
    "open_container",
    "open_sharepoint",
    "snapshot_name",
    "sync",
    "wanted",
]
