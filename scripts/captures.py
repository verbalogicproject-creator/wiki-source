"""Bounded access to reviewed, immutable football research sources."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlencode, urlsplit
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

if __package__:
    from . import reader
    from .primary import primary_source
else:
    import reader
    from primary import primary_source


class Direct(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch_document(url):
    request = Request(url, headers={"User-Agent": "WikiSource/0.4 (football research)"})
    with build_opener(Direct()).open(request, timeout=reader.remaining(25)) as response:
        data = response.read(6_000_001)
        if len(data) > 6_000_000:
            raise ValueError("Source exceeds the document limit")
        return data.decode(response.headers.get_content_charset() or "utf-8")


def capture(root, edition, url, fetch=fetch_document, checked=None, *, expected_sha256=None):
    """One successful read per edition and URL across all research processes."""
    if expected_sha256 is not None and (
        not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)
    ):
        raise ValueError("Expected a lowercase SHA-256 document fingerprint")

    def verify(document):
        if expected_sha256 is not None and sha256(document.encode()).hexdigest() != expected_sha256:
            raise ValueError("Archive content changed since review")

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(root / "source-captures.sqlite", timeout=120)) as db:
        db.execute(
            "create table if not exists captures(edition text, url text, checked text, document text, primary key(edition,url))"
        )
        # Lock just this document. A provider cooldown need not block cached reads or other hosts.
        with reader.document_lock(root, edition + "\0" + url):
            row = db.execute(
                "select checked,document from captures where edition=? and url=?",
                (edition, url),
            ).fetchone()
            if row:
                verify(row[1])
                return row
            for attempt in range(4):
                try:
                    with reader.provider_slot(urlsplit(url).hostname, root):
                        document = fetch(url)
                    break
                except HTTPError as exc:
                    if exc.code not in (429, 503) or attempt == 3:
                        raise
            verify(document)
            checked = checked or reader.now()
            with db:
                db.execute(
                    "insert or ignore into captures values(?,?,?,?)",
                    (edition, url, checked, document),
                )
            saved = db.execute(
                "select checked,document from captures where edition=? and url=?",
                (edition, url),
            ).fetchone()
            verify(saved[1])
            return saved


def identity(root, edition, row, languages, batch=None):
    entity = row["entity"]
    if not re.fullmatch(r"Q[1-9]\d*", entity):
        raise ValueError("Invalid Wikidata entity")
    revision = row.get("wikidata_revision", row.get("revision"))
    if revision is not None and (type(revision) is not int or revision < 1):
        raise ValueError("Invalid Wikidata revision")
    url = f"https://www.wikidata.org/wiki/Special:EntityData/{entity}.json"
    if batch and batch[1][entity].get("lastrevid") == revision:
        checked, data = batch[0], batch[1][entity]
    else:
        checked, document = capture(
            root,
            edition,
            url + ("?" + urlencode({"revision": revision}) if revision else ""),
        )
        data = json.loads(document)["entities"][entity]
    pinned = data["lastrevid"]
    if (
        data["id"] != entity
        or not isinstance(pinned, int)
        or (revision and pinned != revision)
    ):
        raise ValueError("Wrong Wikidata entity or revision")
    for language in languages:
        if (
            data["sitelinks"].get(language + "wiki", {}).get("title")
            != row["titles"][language]
        ):
            raise ValueError(
                f"Wikidata {entity} does not link to the reviewed {language} title"
            )
    return dict(
        entity=entity,
        titles=row["titles"],
        aliases=row.get("aliases", []),
        url=url + "?" + urlencode({"revision": pinned}),
        revision=pinned,
        checked=checked,
    )


def identity_batch(root, edition, rows, languages):
    ids = sorted(r["entity"] for r in rows)
    if not ids or len(ids) > 50 or any(not re.fullmatch(r"Q[1-9]\d*", i) for i in ids):
        raise ValueError("Expected up to 50 Wikidata club IDs")
    query = urlencode(
        dict(
            action="wbgetentities",
            format="json",
            ids="|".join(ids),
            props="sitelinks|info",
            sitefilter="|".join(lang + "wiki" for lang in languages),
        )
    )
    checked, document = capture(
        root, edition, "https://www.wikidata.org/w/api.php?" + query
    )
    return checked, json.loads(document)["entities"]


def archive_source(root, edition, record, approved_hosts):
    url = record["url"]
    parsed = urlsplit(url)
    host = parsed.netloc.lower()
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or parsed.fragment
    ):
        raise ValueError("Expected a direct HTTPS capture URL")
    if not re.fullmatch(r"[a-z]{2,3}", record["language"]):
        raise ValueError("Expected the language of the original passage")
    kind = record["kind"]
    if kind == "openfootball":
        match = re.fullmatch(
            r"/openfootball/football\.json/([0-9a-f]{40})/(.+\.json)", parsed.path
        )
        if host != "raw.githubusercontent.com" or not match or parsed.query:
            raise ValueError(
                "OpenFootball results require a full commit-pinned football.json URL"
            )
        revision = match[1]
    elif kind == "archive" and host in approved_hosts:
        revision = None
    else:
        raise ValueError("Unapproved archive origin")
    checked, document = capture(root, edition, url, expected_sha256=record.get("document_sha256"))
    fingerprint = sha256(document.encode()).hexdigest()
    if kind == "openfootball":
        selector = {k: record["match"][k] for k in ("date", "team1", "team2")}
        matches = json.loads(document)["matches"]
        found = [
            i
            for i, m in enumerate(matches)
            if all(m.get(k) == v for k, v in selector.items())
        ]
        if len(found) != 1 or not matches[found[0]].get("score", {}).get("ft"):
            raise ValueError("Expected one completed OpenFootball result")
        start = re.search(r'"matches"\s*:\s*\[', document).end()
        decoder = json.JSONDecoder()
        for _ in range(found[0] + 1):
            while document[start] in " \t\r\n,":
                start += 1
            item, end = decoder.raw_decode(document, start)
            passage, start = document[start:end], end
        if item != matches[found[0]]:
            raise ValueError("OpenFootball row does not match the original document")
        searchable = document
    else:
        passage = record["passage"]
        searchable = "\n".join(b["text"] for b in reader.passages(document))
        if passage in document:
            searchable = document
    metadata = {**record, "checked": checked}
    source = primary_source(metadata, passage, searchable)
    source.update(
        language=record["language"],
        revision=revision or fingerprint,
        document_sha256=fingerprint,
    )
    return source


def lookup_passages(passages, query, limit=2):
    """Search only the frozen passages the caller made available to this worker."""
    if (
        not isinstance(query, str)
        or not 1 <= len(query.strip()) <= 500
        or type(limit) is not int
        or not 1 <= limit <= 5
    ):
        raise ValueError(
            "Supply a query of 1–500 characters and a result limit from 1 to 5"
        )
    terms = set(re.findall(r"\w+", query.casefold()))
    matches = []
    for passage in passages:
        content = passage.get("passage", passage.get("text", ""))
        label = str(passage["id"])
        if not isinstance(content, str) or not 1 <= len(content) <= 5000:
            raise ValueError("Expected bounded frozen passage text")
        words = set(re.findall(r"\w+", (label + " " + content).casefold()))
        score = len(terms & words)
        if label.casefold() == query.strip().casefold():
            score += len(terms) + 1
        if score:
            matches.append((-score, label, passage))
    return [p for _, _, p in sorted(matches, key=lambda item: item[:2])[:limit]]


def revision_index(root, edition, rows, languages):
    """Resolve the page ID and entity of every reviewed revision in two bounded batch requests."""
    index = {}
    for language in languages:
        expected = {row["revisions"][language]: row for row in rows}
        query = urlencode(
            dict(
                action="query",
                format="json",
                formatversion=2,
                revids="|".join(map(str, sorted(expected))),
                prop="revisions|pageprops",
                rvprop="ids",
                ppprop="wikibase_item",
            )
        )
        checked, document = capture(
            root, edition, f"https://{language}.wikipedia.org/w/api.php?" + query
        )
        pages = json.loads(document)["query"]["pages"]
        for page in pages:
            for rev in page.get("revisions", []):
                rid = rev["revid"]
                row = expected[rid]
                if (
                    page["title"] != row["titles"][language]
                    or page["pageprops"]["wikibase_item"] != row["entity"]
                ):
                    raise ValueError(
                        f"Revision {language}/{rid} belongs to another club"
                    )
                index[language, rid] = dict(
                    title=page["title"],
                    revision=rid,
                    language=language,
                    pageid=page["pageid"],
                    entity=row["entity"],
                    checked=checked,
                    url=f"https://{language}.wikipedia.org/wiki/Special:PermanentLink/{rid}",
                    attribution="Wikipedia contributors · CC BY-SA 4.0",
                )
        if any((language, rid) not in index for rid in expected):
            raise ValueError("Missing reviewed Wikipedia revision")
    return index


def read_indexed(root, edition, page):
    """Download one immutable revision through Wikimedia's HTML endpoint."""
    from urllib.parse import quote
    from html.parser import HTMLParser

    class Pin(HTMLParser):
        def __init__(self):
            super().__init__()
            self.about = self.pageid = None

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if tag == "html":
                self.about = values.get("about")
            if tag == "meta" and values.get("property") == "mw:pageId":
                self.pageid = values.get("content")

    lang, rid = page["language"], page["revision"]
    title = quote(page["title"].replace(" ", "_"), safe="")
    url = f"https://{lang}.wikipedia.org/api/rest_v1/page/html/{title}/{rid}"
    checked, document = capture(root, edition, url)
    pin = Pin()
    pin.feed(document[:8000])
    about = urlsplit(pin.about or "")
    if (
        about.netloc != f"{lang}.wikipedia.org"
        or not re.fullmatch(r"/wiki/[^/]+/revision/" + str(rid), about.path)
        or pin.pageid != str(page["pageid"])
    ):
        raise ValueError(f"HTML revision or page ID mismatch for {lang}/{rid}")
    return {**page, "checked": checked}, reader.passages(document)
