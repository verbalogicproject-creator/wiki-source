"""Anonymous MediaWiki reader. Page titles identify candidates; revisions identify evidence."""

import json
import subprocess
from pathlib import Path
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from html.parser import HTMLParser
from dataclasses import dataclass, field

VERSION = "0.3.0"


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
            with urlopen(request, timeout=25) as response:
                data = response.read(12_000_001)
            if len(data) > 12_000_000:
                raise ValueError("Page exceeds the per-request limit")
            result = json.loads(data)
            error = result.get("error", {})
            if error.get("code") == "maxlag" and attempt < 2:
                time.sleep(5)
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
            time.sleep(int(wait))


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
    result = []
    for node in root.elements():
        if re.fullmatch("h[1-6]", node.tag):
            section = node.text()
            anchor = node.attrs.get("id", section.replace(" ", "_"))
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
    result = subprocess.run(["node", str(helper), page["title"], str(page["revision"]), page["language"]],
                            text=True, capture_output=True, timeout=90)
    if result.returncode:
        raise ValueError("MediaWiki MCP read failed. Check npm ci --prefix mcp and retry the job. " + result.stderr[-600:])
    item = json.loads(result.stdout)
    if (item["pageId"], item["revisionId"]) != (page["pageid"], page["revision"]):
        raise ValueError("Pinned revision mismatch")
    return passages(item["html"])
