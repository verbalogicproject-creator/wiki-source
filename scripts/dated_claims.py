"""Capture a fresh primary-source passage for a dated editorial decision."""
from datetime import datetime
from uuid import uuid4
from .captures import archive_source


def reopen(root, edition, record, hosts, *, capture=archive_source):
    # Review reads the publication again even if discovery and review share a day.
    source = capture(root, edition + "-" + uuid4().hex, record, hosts)
    if source["url"] != record["url"] or source["passage"] != record["passage"]:
        raise ValueError("Reopened evidence differs from the reviewed passage")
    checked = datetime.fromisoformat(source["checked"].replace("Z", "+00:00"))
    if checked.utcoffset() is None or not source["document_sha256"]:
        raise ValueError("A dated claim requires a timestamped document fingerprint")
    return source
