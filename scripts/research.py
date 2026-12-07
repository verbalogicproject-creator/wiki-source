"""Build and reopen portable research bundles from bounded, revision-pinned reads."""

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from collections import Counter
from functools import wraps
from urllib.parse import unquote, urlsplit, urlencode
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler

if __package__:
    from . import reader
    from .selection import model_selector
else:
    import reader
    from selection import model_selector

PROFILES = json.loads(
    Path(__file__).with_name("profiles.json").read_text(encoding="utf8")
)
CLUB_LANGUAGES = {
    "it": dict(
        fields={
            "Fondazione": "Quando è stato fondato il club?",
            "Stadio": "Dove giochiamo?",
            "Soprannomi": "Quali sono i nostri soprannomi?",
        },
        sections=["storia", "tifoseria", "rivalità", "stadio", "palmarès"],
        follow=["derby", "finale", "campionato"],
        section_question="Che cosa racconta {title} su {section}?",
    ),
    "es": dict(
        fields={
            "Fundación": "¿Cuándo se fundó el club?",
            "Estadio": "¿Dónde jugamos?",
            "Apodo(s)": "¿Cuáles son nuestros apodos?",
        },
        sections=["historia", "afición", "rivalidades", "estadio", "palmarés"],
        follow=["derbi", "final", "campeonato"],
        section_question="¿Qué cuenta {title} sobre {section}?",
    ),
    "nl": dict(
        fields={
            "Opgericht": "Wanneer is de club opgericht?",
            "Stadion": "Waar spelen we?",
            "Bijnaam": "Wat is onze bijnaam?",
        },
        sections=["geschiedenis", "supporters", "rivaliteit", "stadion", "erelijst"],
        follow=["derby", "finale", "kampioenschap"],
        section_question="Wat vertelt {title} over {section}?",
    ),
}


def google_titles(title, question):
    """Discover Wikipedia and approved primary publisher pages through Google."""
    key, engine = os.getenv("GOOGLE_SEARCH_API_KEY"), os.getenv(
        "GOOGLE_SEARCH_ENGINE_ID"
    )
    if not key or not engine:
        return []
    params = urlencode(dict(key=key, cx=engine, q=title + " " + question, num=5))
    with urlopen(
        "https://www.googleapis.com/customsearch/v1?" + params,
        timeout=reader.remaining(10),
    ) as response:
        hits = json.load(response).get("items", [])
    leads = []
    for hit in hits:
        url = hit.get("link", "")
        title = wiki_title({"href": url})
        if title:
            leads.append(title)
        elif publisher(url):
            leads.append(url)
    return leads


def publisher(url):
    hosts = (
        "uefa.com",
        "premierleague.com",
        "thefa.com",
        "fifa.com",
        "festival-cannes.com",
        "berlinale.de",
        "legaseriea.it", "figc.it", "laliga.com", "rfef.es", "eredivisie.nl", "knvb.nl",
        "acmilan.com", "ajax.nl",
    )
    host = urlsplit(url).netloc.lower()
    return next(
        (h for h in hosts if url.startswith("https://") and host in (h, "www." + h)),
        None,
    )


def read_publisher(url, subject):
    class Direct(HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    name = publisher(url)
    if not name:
        raise ValueError("Unknown primary publisher")
    with reader.provider_slot(name), build_opener(Direct()).open(
        Request(url, headers={"User-Agent": "WikiSource/0.4"}),
        timeout=reader.remaining(12),
    ) as response:
        data = response.read(2_000_001)
        if len(data) > 2_000_000 or response.headers.get_content_type() != "text/html":
            raise ValueError("Publisher page is unavailable as a bounded HTML capture.")
        html = data.decode(response.headers.get_content_charset() or "utf-8")
    return dict(
        entity=subject["entity"],
        type="primary",
        publisher=name,
        title=urlsplit(url).path,
        url=url,
        checked=reader.now(),
    ), reader.passages(html)


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def norm(value):
    return " ".join(re.findall(r"\w+", value.casefold()))


def read_revision(title, language="en", revision=None):
    if reader.rate_store.get() is None:
        time.sleep(reader.remaining(2))
    page = reader.resolve(title, language)
    if reader.rate_store.get() is None:
        time.sleep(reader.remaining(2))
    if revision is not None:
        if type(revision) is not int or revision <= 0:
            raise ValueError("Expected a positive Wikipedia revision")
        page.update(revision=revision, url=f"https://{language}.wikipedia.org/wiki/Special:PermanentLink/{revision}")
    data = reader.fetch(
        language, action="parse", oldid=page["revision"], prop="text|revid"
    )["parse"]
    if data["revid"] != page["revision"] or data["pageid"] != page["pageid"]:
        raise ValueError("Wikipedia returned a different revision")
    return page, reader.passages(data["text"])


def wiki_title(link, language="en"):
    path = urlsplit(link["href"])
    if path.netloc not in ("", f"{language}.wikipedia.org") or path.fragment:
        return ""
    title = unquote(path.path.removeprefix("/wiki/").removeprefix("./")).replace(
        "_", " "
    )
    return title if path.path.startswith(("/wiki/", "./")) and ":" not in title else ""


def claim(page, block, text, question, topic, focus):
    if page.get("type") == "primary":
        source = dict(
            type="primary",
            publisher=page["publisher"],
            title=page["title"],
            url=page["url"],
            checked=page["checked"],
            published=None,
            passage=text,
            sha256=hashlib.sha256(text.encode()).hexdigest(),
        )
    else:
        source = dict(
            type="wikipedia",
            **{
                k: page[k]
                for k in (
                    "title",
                    "pageid",
                    "language",
                    "revision",
                    "url",
                    "checked",
                    "attribution",
                )
            },
            section=block["section"],
            passage=block["text"],
            location={k: block[k] for k in ("path", "table", "anchor") if k in block},
        )
    source["origin_group"] = (source["url"].split("#")[0] if source["type"] == "primary"
                              else f"wikipedia:{source['language']}:{source['pageid']}")
    return dict(
        subject=page["entity"],
        object=None,
        predicate="research_fact",
        topic=topic,
        value=text,
        status="accepted",
        valid_at=None,
        question=question,
        focus=focus,
        source=source,
    )


def extract(page, blocks, profile):
    claims, links, seen = [], [], set()
    stories = {}
    for b in blocks:
        for rule in profile.get("credits", []):
            if b.get("tag") != "li" or rule["section"] not in map(norm, b["path"]):
                continue
            actor, separator, role = b["text"].partition(rule["separator"])
            if (
                separator
                and 0 < len(role) < 90
                and any(l["label"] == actor and wiki_title(l, page["language"]) for l in b["links"])
            ):
                item = claim(
                    page,
                    b,
                    actor,
                    rule["question"].format(role=role),
                    rule["topic"],
                    page["title"],
                )
                item["predicate"] = rule["topic"]
                claims.append(item)
        table = b.get("table", {})
        cells = table.get("cells", [])
        fields = {}
        for c in cells:
            if len(c["headers"]) == 1 and c["headers"][0]:
                name = norm(c["headers"][0])
                fields[name] = c["value"] if name not in fields else None
        for rule in profile.get("rows", []):
            if (
                len(b["text"]) <= 1500
                and any(c["tag"] == "td" for c in cells)
                and all(fields.get(k) for k in rule["requires"])
            ):
                question = rule["question"].format_map(fields)
                item = claim(
                    page,
                    b,
                    fields[rule["answer"]],
                    question,
                    rule["topic"],
                    page["title"],
                )
                item["source"]["location"]["answer_field"] = rule["answer"]
                item["predicate"] = rule["topic"]
                item["valid_at"] = fields.get("season") or fields.get("date")
                item["aliases"] = [
                    s.format_map(fields) for s in rule.get("aliases", [])
                ]
                claims.append(item)
        if table.get("infobox") and len(cells) == 2 and cells[0]["tag"] == "th":
            label = cells[0]["value"]
            q = profile["fields"].get(label)
            if q and q not in seen and cells[1]["value"] and len(b["text"]) <= 1500:
                item = claim(page, b, cells[1]["value"], q, label, page["title"])
                item["source"]["location"]["answer_field"] = label
                claims.append(item)
                seen.add(q)
        if b.get("tag") != "p" or not 45 <= len(b["text"]) <= 1500:
            continue
        section = next(
            (
                s
                for s in profile["sections"]
                if any(s in h.casefold() for h in b["path"])
            ),
            None,
        )
        if section and section not in seen:
            claims.append(
                claim(
                    page,
                    b,
                    b["text"],
                    profile.get("section_question", "What does {title} record about {section}?").format(
                        title=page["title"], section=section),
                    section,
                    page["title"],
                )
            )
            seen.add(section)
        for link in b["links"]:
            title = wiki_title(link, page["language"])
            if (
                title
                and any(word in norm(title).split() for word in profile["follow"])
                and title not in links
            ):
                links.append(title)
            for rule in profile.get("stories", []):
                label = link["label"].strip()
                if (
                    not title
                    or len(label) < 4
                    or label not in b["text"]
                    or not section
                    or not re.search(rule["target"], title)
                    or not re.search(rule["evidence"], b["text"], re.I)
                ):
                    continue
                subject = (rule["topic"], title)
                if subject in stories or len(stories) >= 12:
                    continue
                question = rule["question"].format(subject=page["title"], target=label)
                story = claim(page, b, b["text"], question, rule["topic"], title)
                story["source"]["location"]["linked_title"] = title
                stories[subject] = story
    links.sort(
        key=lambda title: min(
            (
                i
                for i, word in enumerate(profile["follow"])
                if word in norm(title).split()
            ),
            default=99,
        )
    )
    return (claims + list(stories.values()))[:200], links


def budgeted(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        token = reader.deadline.set(time.monotonic() + kwargs.get("seconds", 80))
        provider_token = reader.rate_store.set(args[0] if args else kwargs["root"])
        try:
            return fn(*args, **kwargs)
        finally:
            reader.rate_store.reset(provider_token)
            reader.deadline.reset(token)

    return run


@budgeted
def research(
    root,
    title,
    kind,
    *,
    question="",
    focus="",
    edition="1",
    max_pages=3,
    seconds=80,
    select=None,
    search=None,
    read=None,
    language="en",
    revision=None,
    exclude_block=None,
    policy_version="",
):
    if kind not in PROFILES or not 1 <= max_pages <= 12 or seconds <= 0:
        raise ValueError(
            "Choose a known profile and a positive budget of up to 12 pages."
        )
    if read is None:
        read = lambda name: read_revision(name, language, revision if name == title else None)
    profile = CLUB_LANGUAGES.get(language, PROFILES[kind]) if kind == "club" else PROFILES[kind]
    job = digest(
        [
            title,
            kind,
            language,
            norm(question),
            focus,
            edition,
            max_pages,
            profile,
            bool(select),
            policy_version,
            *([revision] if revision is not None else []),
        ]
    )
    directory = Path(root) / job
    directory.mkdir(parents=True, exist_ok=True)
    with closing(
        sqlite3.connect(directory / "job.sqlite", timeout=reader.remaining(120))
    ) as lock, lock:
        lock.execute("create table if not exists result(data text)")
        lock.execute("begin immediate")
        saved = lock.execute("select data from result").fetchone()
        if saved:
            return json.loads(saved[0])
        with closing(
            sqlite3.connect(
                Path(root) / (digest(["pages", edition, language]) + ".sqlite"),
                timeout=reader.remaining(180),
            )
        ) as db:
            db.execute(
                "create table if not exists pages(title text primary key,data text)"
            )

            def get(name):
                cache_key = (
                    f"{name}#oldid={revision}"
                    if name == title and revision is not None
                    else name
                )
                with reader.document_lock(
                    root, digest(["page", edition, language, cache_key])
                ):
                    row = db.execute(
                        "select data from pages where title=?", (cache_key,)
                    ).fetchone()
                    if row:
                        return json.loads(row[0])
                    data = (
                        read_publisher(name, page)
                        if name.startswith("https://") and name != title
                        else read(name)
                    )
                    with db:
                        db.execute(
                            "insert or ignore into pages values(?,?)",
                            (cache_key, json.dumps(data)),
                        )
                    return json.loads(
                        db.execute(
                            "select data from pages where title=?", (cache_key,)
                        ).fetchone()[0]
                    )

            page, blocks = get(title)
            if revision is not None and page["revision"] != revision:
                raise ValueError(
                    "Cached page revision differs from the reviewed revision"
                )
            if exclude_block:
                blocks = [b for b in blocks if not exclude_block([page["title"], b])]
            if kind == "club" and language == "he":
                profile = {
                    **profile,
                    "fields": {
                        "תאריך ייסוד": "מתי הוקם המועדון?",
                        "אצטדיון": "מה האצטדיון הביתי שלנו?",
                        "כינוי": "מה הכינוי שלנו?",
                    },
                    "sections": [
                        "הקמה",
                        "היסטוריה",
                        "אוהדים",
                        "יריבות",
                        "תארים",
                        "שנות",
                    ],
                    "follow": ["דרבי", "גמר", "אליפות", "יריבות"],
                }
            claims, links = extract(page, blocks, profile)
            entities = {page["entity"]: page["title"]}
            candidates = [(page, b) for b in blocks]
            if question:
                terms = set(norm(question + " " + focus).split()) - set(
                    "what was the for who were that they did and how why their".split()
                )
                related = [
                    wiki_title(l, language) for b in blocks for l in b["links"] if wiki_title(l, language)
                ]
                ranked = sorted(
                    dict.fromkeys(related),
                    key=lambda t: -len(terms & set(norm(t).split())),
                )
                links = [t for t in ranked if terms & set(norm(t).split())] + links
                if search:
                    links = list(search(title, question)) + links
            for linked in list(dict.fromkeys(links))[: max_pages - 1]:
                reader.remaining(seconds)
                try:
                    child, paragraphs = get(linked)
                except ValueError as exc:
                    if str(exc).startswith("Missing or ambiguous article"):
                        continue
                    raise
                if child.get("type") == "primary":
                    child = dict(child, entity=page["entity"])
                if exclude_block:
                    paragraphs = [
                        b for b in paragraphs if not exclude_block([child["title"], b])
                    ]
                candidates.extend((child, b) for b in paragraphs)
                if child.get("type") == "primary":
                    continue
                entities[child["entity"]] = child["title"]
                lead = next(
                    (
                        b
                        for b in paragraphs
                        if b.get("tag") == "p"
                        and b["section"] == "Lead"
                        and 40 <= len(b["text"]) <= 1500
                        and norm(child["title"].split(" (")[0]) in norm(b["text"])
                    ),
                    None,
                )
                if lead:
                    label = child["title"]
                    intro = claim(
                        child,
                        lead,
                        lead["text"],
                        f"Tell me about {label}.",
                        "background",
                        label,
                    )
                    group_pattern = profile.get("group_definition")
                    group = group_pattern and re.search(
                        group_pattern, lead["text"], re.I
                    )
                    intro["aliases"] = (
                        [f"Who were the {label.removeprefix('The ')}?"]
                        if group
                        else [f"What is the {label}?"]
                    )
                    claims.append(intro)
                    if not group:
                        continue
                    for pattern, follow in profile.get("followups", []):
                        detail = next(
                            (
                                b
                                for b in paragraphs
                                if b.get("tag") == "p"
                                and b != lead
                                and 40 <= len(b["text"]) <= 1500
                                and re.search(pattern, b["text"], re.I)
                                and (
                                    b["section"] == "Lead"
                                    or norm(label) in norm(b["text"])
                                )
                            ),
                            None,
                        )
                        if detail:
                            c = claim(
                                child,
                                detail,
                                detail["text"],
                                follow + " (" + label + ")",
                                "background",
                                label,
                            )
                            c["followups"] = [follow]
                            claims.append(c)
            if question and select:
                found = select(question, focus, page, candidates)
                if found:
                    src, b, value = found
                    if value and value in b["text"]:
                        label = (
                            page["title"]
                            if src.get("type") == "primary"
                            else src["title"]
                        )
                        c = claim(src, b, value, question, "research", label)
                        if focus and re.search(
                            r"\b(they|them|he|she|him|her|that|there|it)\b",
                            question,
                            re.I,
                        ):
                            c["required_focus"] = focus
                        claims.insert(0, c)
            if question:
                claims = [
                    c
                    for c in claims
                    if norm(question)
                    in {norm(c["question"]), *map(norm, c.get("aliases", []))}
                    or (
                        c["focus"] == focus
                        and norm(question) in map(norm, c.get("followups", []))
                    )
                ]
            missing = [question] if question and not claims else []
            if not question:
                covered = {c["topic"] for c in claims}
                missing = [
                    q
                    for k, q in profile["fields"].items()
                    if k not in covered and q not in {c["question"] for c in claims}
                ]
            output = dict(
                schema_version=2,
                subject=dict(id=page["entity"], label=page["title"]),
                destination=None,
                topics=sorted({c["topic"] for c in claims} | {"research"}),
                entities=[dict(id=k, label=v) for k, v in entities.items()],
                claims=claims,
                gaps=[
                    dict(topic="research", reason="No verified passage for " + q)
                    for q in dict.fromkeys(missing)
                ],
            )
            output["job_id"] = digest(output)[:32]
            if not question or claims:
                lock.execute("insert into result values(?)", (json.dumps(output),))
            lock.execute(
                "create table if not exists attempts(question text,status text,checked text)"
            )
            lock.execute(
                "insert into attempts values(?,?,?)",
                (question, "gap" if missing else "covered", reader.now()),
            )
            return output


def lookup(bundle, question, focus=""):
    """Resolve declared questions with an inspectable, revision-bound claim index."""
    q = norm(question)
    matches = [
        (i, c)
        for i, c in enumerate(bundle["claims"])
        if c["status"] == "accepted"
        and (not c.get("required_focus") or c["required_focus"] == focus)
        and (
            q in {norm(c["question"]), *map(norm, c.get("aliases", []))}
            or (focus == c["focus"] and q in map(norm, c.get("followups", [])))
        )
    ]
    if not matches:
        return dict(status="gap", question=question, citations=[])
    if len({(c["subject"], c["value"]) for _, c in matches}) > 1:
        return dict(
            status="clarify",
            choices=[
                dict(
                    index=i,
                    focus=c["focus"],
                    question=c["question"],
                    source=c["source"]["title"],
                )
                for i, c in matches
            ],
            citations=[],
        )
    i, c = matches[0]
    return dict(
        status="answered",
        answer=c["value"],
        focus=c["focus"],
        citations=[
            dict(
                job=bundle["job_id"], index=i, subject=c["subject"], source=c["source"]
            )
        ],
    )


def coverage(root):
    gaps = Counter()
    jobs = []
    for path in sorted(Path(root).glob("*/job.sqlite")):
        with closing(sqlite3.connect(path)) as db:
            if db.execute(
                "select 1 from sqlite_master where name='attempts'"
            ).fetchone():
                gaps.update(
                    q
                    for q, in db.execute(
                        "select question from attempts where status='gap' and question!=''"
                    )
                )
            row = db.execute("select data from result").fetchone()
            if row:
                b = json.loads(row[0])
                jobs.append(
                    dict(
                        subject=b["subject"],
                        questions=[c["question"] for c in b["claims"]],
                        revisions=sorted({c["source"]["url"] for c in b["claims"]}),
                        gaps=b["gaps"],
                    )
                )
    return dict(jobs=jobs, repeated_gaps=gaps.most_common())


def verify(bundle, cases):
    results = []
    for test in cases:
        found = lookup(bundle, test["question"], test.get("focus", ""))
        checks = {"status": found["status"] == test["status"]}
        if test["status"] == "answered":
            citation = next(iter(found["citations"]), {})
            src = citation.get("source", {})
            expected = test["evidence"]
            keys = (
                ("url", "sha256", "passage")
                if "sha256" in expected
                else ("pageid", "revision", "passage")
            )
            checks["answer"] = found.get("answer") == test["answer"]
            checks["citation"] = all(
                key in expected and src.get(key) == expected[key] for key in keys
            )
            checks["field"] = src.get("location", {}).get(
                "answer_field"
            ) == expected.get("field")
            if "subject" in test:
                checks["subject"] = citation.get("subject") == test["subject"]
            if "period" in test:
                index = citation.get("index")
                checks["period"] = (
                    index is not None
                    and bundle["claims"][index]["valid_at"] == test["period"]
                )
            if "section" in expected:
                checks["section"] = src.get("section") == expected["section"]
            if "next_focus" in test:
                checks["continuity"] = found.get("focus") == test["next_focus"]
        else:
            checks["no_citations"] = not found["citations"]
        results.append(
            dict(
                question=test["question"],
                passed=all(checks.values()),
                status=found["status"],
                checks=checks,
            )
        )
    return results


def main():
    import sys

    if __package__:
        from . import packs
    else:
        import packs
    if len(sys.argv) > 1 and sys.argv[1] in packs.COMMANDS:
        return packs.main(sys.argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=[*PROFILES, "coverage", "ask", "verify"])
    parser.add_argument("title", nargs="?")
    parser.add_argument("--store", default=".wiki-source/research")
    parser.add_argument("--language", default="en")
    parser.add_argument("--edition", default="1")
    parser.add_argument("--question", default="")
    parser.add_argument("--focus", default="")
    parser.add_argument("--max-pages", type=int, default=3)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--exam", type=Path)
    args = parser.parse_args()
    if args.kind == "coverage":
        result = coverage(args.store)
    elif not args.title:
        parser.error("Supply a Wikipedia title or the bundle file for ask.")
    elif args.kind == "verify":
        if not args.exam:
            parser.error("Supply --exam with independently authored expected evidence.")
        result = verify(
            json.loads(Path(args.title).read_text(encoding="utf8")),
            json.loads(args.exam.read_text(encoding="utf8")),
        )
    elif args.kind == "ask":
        result = lookup(
            json.loads(Path(args.title).read_text(encoding="utf8")),
            args.question,
            args.focus,
        )
    else:
        result = research(
            args.store,
            args.title,
            args.kind,
            question=args.question,
            focus=args.focus,
            edition=args.edition,
            language=args.language,
            max_pages=args.max_pages,
            search=google_titles,
            select=(
                model_selector(os.environ["OPENAI_API_KEY"])
                if args.question and os.getenv("OPENAI_API_KEY")
                else None
            ),
        )
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(text, encoding="utf8")
    else:
        print(json.dumps(result))
    if args.kind == "verify" and not all(r["passed"] for r in result):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
