"""Evidence captured from a directly inspected publisher's document."""

from datetime import date, datetime, timedelta
from hashlib import sha256
from urllib.parse import urlsplit


def primary_source(metadata, passage, document):
    source = {key: metadata[key] for key in ("publisher", "title", "url", "checked")}
    if not all(isinstance(v, str) and v.strip() for v in source.values()):
        raise ValueError("Missing primary source metadata")
    url = urlsplit(source["url"])
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        raise ValueError("Expected an HTTPS publisher URL")
    if datetime.fromisoformat(source["checked"].replace("Z", "+00:00")).utcoffset() != timedelta(0):
        raise ValueError("Expected a UTC retrieval timestamp")
    published = metadata.get("published")
    if published is not None:
        date.fromisoformat(published)
    if not passage or len(passage) > 1500 or passage not in document:
        raise ValueError("Excerpt must match the saved publisher document")
    return dict(source, type="primary", origin_group=source["url"].split("#")[0], published=published, passage=passage,
                sha256=sha256(passage.encode("utf-8")).hexdigest())
