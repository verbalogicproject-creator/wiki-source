"""Anonymous MediaWiki reader. Page titles identify candidates; revisions identify evidence."""

import json
from hashlib import sha256
from contextlib import closing, contextmanager
from email.utils import parsedate_to_datetime
import sqlite3
import subprocess
from pathlib import Path
import re
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from html.parser import HTMLParser
from dataclasses import dataclass, field

VERSION = "0.3.0"
deadline = ContextVar("research_deadline", default=None)
rate_store = ContextVar("research_rate_store", default=None)


@contextmanager
def document_lock(root, key):
    locks = Path(root) / "capture-locks"
    locks.mkdir(parents=True, exist_ok=True)
    with closing(
        sqlite3.connect(
            locks / sha256(key.encode()).hexdigest(), timeout=remaining(180)
        )
    ) as lock, lock:
        lock.execute("begin immediate")
        yield


@contextmanager
def provider_slot(host, root=None):
    """Share request spacing and provider backoff between processes using one state directory."""
    root = root if root is not None else rate_store.get()
    if root is None:
        yield
        return
    provider = (
        "wikimedia" if host.endswith((".wikipedia.org", ".wikidata.org")) else host
    )
    spacing = 2.5 if provider == "wikimedia" else 1.0
    with closing(
        sqlite3.connect(Path(root) / "providers.sqlite", timeout=remaining(90))
    ) as db:
        db.execute(
            "create table if not exists slots(provider text primary key, next real)"
        )
        while True:
            with db:
                db.execute("begin immediate")
                row = db.execute(
                    "select next from slots where provider=?", (provider,)
                ).fetchone()
                current = time.time()
                wait = row[0] - current if row else 0
                if wait <= 0:
                    db.execute(
                        "insert or replace into slots values (?,?)",
                        (provider, current + spacing),
                    )
                    break
            time.sleep(remaining(wait))
        try:
            yield
        except HTTPError as exc:
            if exc.code in (429, 503):
                delay = exc.headers.get("Retry-After", "5")
                try:
                    until = (
                        time.time() + int(delay)
                        if delay.isdigit()
                        else parsedate_to_datetime(delay).timestamp()
                    )
                except (ValueError, TypeError):
                    until = time.time() + 5
                with db:
                    db.execute(
                        "update slots set next=max(next, ?) where provider=?",
                        (until, provider),
                    )
            raise


def remaining(maximum):
    end = deadline.get()
    if end is None:
        return maximum
    left = end-time.monotonic()
    if left <= 0:
        raise TimeoutError("Research time budget reached. Resume the saved job.")
    return min(left,maximum)


def now():
    return datetime.now(timezone.utc).isoformat()


def fetch(language, **params):
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,18}", language):
        raise ValueError("Invalid Wikipedia language code")
    url = f"https://{language}.wikipedia.org/w/api.php?" + urlencode(
        dict(format="json", formatversion=2, maxlag=5, **params)
    )
    request = Request(
        url,
        headers={
            "User-Agent": "WikiSource/0.1 (personal research; github.com/verbalogicproject-creator/Football-ai)"
        },
    )
    for attempt in range(3):
        try:
            with provider_slot(f"{language}.wikipedia.org"), urlopen(request, timeout=remaining(25)) as response:
                data = response.read(12_000_001)
            if len(data) > 12_000_000:
                raise ValueError("Page exceeds the per-request limit")
            result = json.loads(data)
            error = result.get("error", {})
            if error.get("code") == "maxlag" and attempt < 2:
                time.sleep(remaining(5))
                continue
            if error:
                raise ValueError(error.get("info", "Wikipedia API error"))
            return result
        except HTTPError as exc:
            wait = exc.headers.get("Retry-After", "5")
            if (
                exc.code not in (429, 503)
                or attempt == 2
                or not wait.isdigit()
                or int(wait) > 30
            ):
                raise
            time.sleep(remaining(int(wait)))


def resolve(title, language):
    page = fetch(
        language,
        action="query",
        titles=title,
        redirects=1,
        prop="pageprops|revisions",
        rvprop="ids|timestamp",
    )["query"]["pages"][0]
    if (
        page.get("missing")
        or page.get("ns") != 0
        or "disambiguation" in page.get("pageprops", {})
    ):
        raise ValueError("Missing or ambiguous article: " + title)
    rev = page["revisions"][0]["revid"]
    return dict(
        title=page["title"],
        pageid=page["pageid"],
        language=language,
        revision=rev,
        entity=page.get("pageprops", {}).get("wikibase_item")
        or f"wp:{language}:{page['pageid']}",
        url=f"https://{language}.wikipedia.org/wiki/Special:PermanentLink/{rev}",
        attribution="Wikipedia contributors · CC BY-SA 4.0",
        checked=now(),
    )


@dataclass
class Element:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)

    def elements(self):
        for item in self.children:
            if isinstance(item, Element):
                yield item
                yield from item.elements()

    def classes(self):
        return self.attrs.get("class", "").split()

    def text(self):
        def contents(element):
            if (
                element.tag in {"style", "script", "sup"}
                or "mw-editsection" in element.classes()
            ):
                return ""
            if element.tag in {"br", "li"}:
                return (
                    " "
                    + "".join(
                        contents(child) if isinstance(child, Element) else child
                        for child in element.children
                    )
                    + " "
                )
            return "".join(
                contents(child) if isinstance(child, Element) else child
                for child in element.children
            )

        return " ".join(contents(self).split())


class ArticleHTML(HTMLParser):
    void = frozenset(
        {
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
        }
    )

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = Element("root")
        self.stack = [self.root]
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        element = Element(tag, {name: value or "" for name, value in attrs})
        self.stack[-1].children.append(element)
        if tag not in self.void:
            self.stack.append(element)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.void:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def passages(html):
    root = ArticleHTML(html).root
    section, anchor = "Lead", ""
    headings = {}
    locations = {}
    for table_index, table in enumerate(n for n in root.elements() if n.tag == "table"):
        caption = next(
            (
                c.text()
                for c in table.children
                if isinstance(c, Element) and c.tag == "caption"
            ),
            "",
        )
        groups = [
            table,
            *(
                g
                for g in table.children
                if isinstance(g, Element) and g.tag in ("thead", "tbody", "tfoot")
            ),
        ]
        headers, spans, last_header = {}, {}, False
        for row_index, row in enumerate(
            r
            for group in groups
            for r in group.children
            if isinstance(r, Element) and r.tag == "tr"
        ):
            cells = [
                c
                for c in row.children
                if isinstance(c, Element) and c.tag in ("th", "td")
            ]
            header = bool(cells) and all(c.tag == "th" for c in cells)
            if header and not last_header:
                headers.clear()
            last_header = header
            columns, occupied = [], dict(spans)
            spans = {i: n - 1 for i, n in spans.items() if n > 1}
            pos = 0
            for cell in cells:
                while pos in occupied:
                    pos += 1

                def extent(key):
                    value = cell.attrs.get(key, "1")
                    return (
                        min(int(value), 100)
                        if re.fullmatch(r"[1-9]\d{0,2}", value)
                        else 1
                    )

                width = extent("colspan")
                for i in range(pos, pos + width):
                    if header:
                        headers[i] = " / ".join(
                            filter(None, (headers.get(i), cell.text()))
                        )
                    if extent("rowspan") > 1:
                        spans[i] = extent("rowspan") - 1
                columns.append(
                    {
                        "headers": list(
                            dict.fromkeys(
                                headers.get(i, "") for i in range(pos, pos + width)
                            )
                        ),
                        "value": cell.text(),
                        "tag": cell.tag,
                    }
                )
                pos += width
            locations[id(row)] = dict(
                caption=caption,
                table_index=table_index,
                row_index=row_index,
                row_label=next(
                    (c.text() for c in cells if c.tag == "th" and not header), ""
                ),
                infobox="infobox" in table.classes(),
                cells=columns,
                notes=[
                    {"label": n.text(), "href": n.attrs["href"]}
                    for n in row.elements()
                    if n.tag == "a" and "#cite_note" in n.attrs.get("href", "")
                ],
            )
    result = []
    for node in root.elements():
        if re.fullmatch("h[1-6]", node.tag):
            section = node.text()
            anchor = node.attrs.get("id", section.replace(" ", "_"))
            level = int(node.tag[1])
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = section
        if node.tag not in ("p", "tr", "li"):
            continue
        cells = [
            v.text()
            for v in node.children
            if isinstance(v, Element) and v.tag in ("td", "th")
        ]
        text = " | ".join(cells) if cells else node.text()
        if not text or len(text) > 5000:
            continue
        result.append(
            dict(
                section=section,
                anchor=anchor,
                text=text,
                path=list(headings.values()),
                **({"table": locations[id(node)]} if id(node) in locations else {}),
                tag=node.tag,
                links=[
                    dict(label=v.text(), href=v.attrs["href"])
                    for v in node.elements()
                    if v.tag == "a" and v.attrs.get("href")
                ][:80],
            )
        )
    return result


def pinned(page):
    helper = Path(__file__).resolve().parents[1] / "mcp/read-revision.mjs"
    result = subprocess.run(
        ["node", str(helper), page["title"], str(page["revision"]), page["language"]],
        text=True,
        capture_output=True,
        timeout=90,
    )
    if result.returncode:
        raise ValueError(
            "MediaWiki MCP read failed. Check npm ci --prefix mcp and retry the job. "
            + result.stderr[-600:]
        )
    item = json.loads(result.stdout)
    if (item["pageId"], item["revisionId"]) != (page["pageid"], page["revision"]):
        raise ValueError("Pinned revision mismatch")
    return passages(item["html"])
