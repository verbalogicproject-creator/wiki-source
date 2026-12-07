"""Build and query portable, revision-pinned evidence packs."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import quote, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


COMMANDS = ("scout", "ask-pack", "refresh", "enrich", "open-citation")
KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")
HASH = re.compile(r"[0-9a-f]{64}")
OFFICIAL = {"developers.openai.com", "learn.chatgpt.com"}
QUESTION_BREAK = re.compile(
    r"\?\s*|\s+(?:and|also|plus)\s+(?=(?:how|what|when|where|which|who|why|does|do|is|are|can|will)\b)",
    re.IGNORECASE,
)
INSTALL_FOLLOWUP = re.compile(
    r"where (?:can|could|should|do|would) (?:i|we|they|(?:(?:my|our) )?teammates) install (?:it|them|that)"
)
STOP = set("a an and at about can do does for from how i in is it me of on or tell the to using use what where which with you".split())


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(data.encode("utf-8")).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value, *, replace=True):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as stream:
            stage = Path(stream.name)
            json.dump(value, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        if replace:
            stage.replace(path)
        else:
            os.link(stage, path)
    finally:
        if stage is not None:
            stage.unlink(missing_ok=True)


def urls(source):
    provider = source["provider"]
    if provider == "openai":
        url = urlsplit(source["url"])
        if (
            url.scheme != "https" or url.netloc not in OFFICIAL
            or not url.path.endswith(".md") or url.query or url.fragment
        ):
            raise ValueError("Use an official OpenAI Markdown source URL.")
        return (urlunsplit(url._replace(path=url.path[:-3])), source["url"], None)
    if provider == "github":
        repo, commit, path = (source[k] for k in ("repo", "commit", "path"))
        if (
            not re.fullmatch(r"[\w.-]+/[\w.-]+", repo)
            or any(p in (".", "..") for p in repo.split("/"))
            or not re.fullmatch(r"[a-f0-9]{40}", commit)
            or any(p in ("", ".", "..") for p in path.split("/"))
        ):
            raise ValueError("Use a GitHub owner/repo, full commit SHA and file path.")
        target = f"{repo}/{commit}/{quote(path, safe='/')}"
        return (
            "https://github.com/" + target.replace(f"/{commit}/", f"/blob/{commit}/", 1),
            "https://raw.githubusercontent.com/" + target,
            commit,
        )
    if provider == "arxiv":
        paper = source["paper"]
        if not re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z.-]+/\d{7})v[1-9]\d*", paper):
            raise ValueError("Use an arXiv identifier with an explicit version.")
        url = f"https://arxiv.org/html/{paper}"
        return url, url, paper
    raise ValueError(f"Unsupported provider {provider!r}.")


class Direct(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url):
    request = Request(url, headers={"User-Agent": "WikiSource/0.5 (public evidence research)"})
    with build_opener(Direct()).open(request, timeout=25) as response:
        content = response.read(2_000_001)
    if len(content) > 2_000_000:
        raise ValueError("Source exceeds the 2 MB document limit.")
    return content.decode("utf-8-sig")


def compact(text):
    return " ".join(text.split())


def norm(text):
    return " " + " ".join(re.findall(r"\w+", text.casefold())) + " "


class PaperSections(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_article = False
        self.heading = ""
        self.tag = None
        self.parts = []
        self.anchor = None
        self.sections = []

    def handle_starttag(self, tag, attrs):
        if tag == "article":
            self.in_article = True
        if self.in_article and self.tag is None and re.fullmatch(r"h[1-6]|p", tag):
            self.tag = tag
            self.parts = []
            self.anchor = dict(attrs).get("id")

    def handle_data(self, text):
        if self.tag:
            self.parts.append(text)

    def handle_endtag(self, tag):
        if tag == self.tag:
            block = compact("".join(self.parts))
            if tag == "p" and self.heading and block:
                self.sections.append((self.heading, block, self.anchor))
            elif tag.startswith("h"):
                self.heading = re.sub(r"^\d+(?:\.\d+)*\s+", "", block)
            self.tag = None
        if tag == "article":
            self.in_article = False


def sections(document, source):
    if source["provider"] == "arxiv":
        paper = source["paper"]
        if f"/abs/{paper}\"" not in document or not re.search(rf"arXiv:{re.escape(paper)}\s", document):
            raise ValueError(f"The fetched HTML does not identify arXiv revision {paper}.")
        parser = PaperSections()
        parser.feed(document)
        if not parser.sections:
            raise ValueError(f"No readable sections in arXiv revision {paper}.")
        return parser.sections
    headings = []
    fence = None
    offset = 0
    for line in document.splitlines(keepends=True):
        delimiter = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if delimiter:
            marker = delimiter[1]
            if not fence:
                fence = marker
            elif marker.startswith(fence) and not line[delimiter.end():].strip():
                fence = None
        elif not fence and (heading := re.match(r"^#{1,6}[ \t]+(.+)", line)):
            headings.append((heading[1].strip(), offset, offset + len(line)))
        offset += len(line)
    rows = []
    if not headings:
        return [("File", document, None)]
    for index, (title, _, start) in enumerate(headings):
        end = headings[index + 1][1] if index + 1 < len(headings) else len(document)
        anchor = re.sub(r"[^\w -]", "", title.casefold()).replace(" ", "-")
        rows.append((title, document[start:end], anchor))
    return rows


def words(text):
    return set(norm(text).split()) - STOP


def harvest(blocks, source, topics):
    """Extract bounded reference passages when a brief has no reviewed selections."""
    ranked = []
    for section, text, anchor in blocks:
        for paragraph in re.split(r"\n\s*\n", text):
            excerpt = compact(paragraph)
            matches = words(section + " " + excerpt) & topics
            if matches and 30 <= len(excerpt) <= 650 and excerpt[0] not in "<|[{":
                ranked.append((len(matches), section, excerpt, anchor))
    rows = sorted(set(ranked), key=lambda row: (-row[0], row[1], row[2]))[:5]
    canonical = urls(source)[0]
    return [
        dict(id="excerpt-" + digest([canonical, section, excerpt])[:20],
             text=excerpt, section=section, name=section, anchor=anchor)
        for _, section, excerpt, anchor in rows
    ]


def google_discover(domain, *, get=fetch):
    key = os.environ.get("GOOGLE_SEARCH_API_KEY")
    engine = os.environ.get("GOOGLE_SEARCH_ENGINE_ID")
    if not key or not engine or os.environ.get("WIKI_SOURCE_GOOGLE_FREE_QUOTA") != "1":
        return {"status": "unavailable", "leads": []}
    params = urlencode(dict(key=key, cx=engine, q=domain, num=5))
    payload = json.loads(get("https://www.googleapis.com/customsearch/v1?" + params))
    return {"status": "searched", "leads": [hit["link"] for hit in payload.get("items", [])
                                           if hit.get("link", "").startswith("https://")]}


def capture(source, store, get):
    canonical, url, version = urls(source)
    document = get(url)
    body_hash = sha256(document.encode("utf-8")).hexdigest()
    path = store / "documents" / f"{body_hash}.json"
    if not path.is_file():
        write(path, {"document": document})
    return dict(
        canonical=canonical, retrieved_from=url, revision=version or body_hash,
        sha256=body_hash, checked=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        provider=source["provider"],
    ), document


def validate_brief(brief):
    if brief.get("format") != 1 or not KEY.fullmatch(brief["id"]):
        raise ValueError("Use brief format 1 and a lowercase pack ID.")
    ids, sources = set(), set()
    if not compact(brief["domain"]) or not compact(brief["title"]) or not brief["sources"]:
        raise ValueError("Supply a domain, title and at least one official source.")
    for source in brief["sources"]:
        url = urls(source)[1]
        if url in sources:
            raise ValueError(f"Give each source URL once: {url}.")
        sources.add(url)
        for passage in source.get("passages", []):
            key = passage["id"]
            if not KEY.fullmatch(key) or key in ids:
                raise ValueError(f"Use a distinct lowercase passage ID: {key}.")
            if not compact(passage["text"]) or not compact(passage["section"]):
                raise ValueError(f"Supply a source excerpt and section for {key}.")
            ids.add(key)
    keys = set()
    for claim in brief.get("claims", []):
        key = claim["id"]
        if not KEY.fullmatch(key) or key in keys:
            raise ValueError(f"Use a distinct lowercase claim ID: {key}.")
        if not claim["evidence"] or not set(claim["evidence"]) <= ids:
            raise ValueError(f"Choose existing evidence for {key}.")
        if not claim["match"] or not all(group and all(p.strip() for p in group) for group in claim["match"]):
            raise ValueError(f"Supply question terms for {key}.")
        keys.add(key)


def archive(store, pack):
    revision = digest(pack)
    path = store / "revisions" / f"{revision}.json"
    if not path.is_file():
        write(path, pack)
    return revision


def build(brief, store, previous=None, get=fetch, *, preserve_coverage=False, retain_questions=()):
    """Fetch source revisions and compare their content before extracting changes."""
    validate_brief(brief)
    store = Path(store)
    rows, records, snapshots, gaps = [], [], {}, []
    previous = previous or {}
    anchor_topics = words(brief["domain"])
    old_expedition = previous.get("expedition", {})
    prior = {row["id"]: row for row in previous.get("sources", [])}
    if previous:
        archive(store, previous)
    for source in brief["sources"]:
        if dependency := source.get("from_paper"):
            repository = "https://github.com/" + source.get("paper_repo", source["repo"])
            linked = any(
                row["source_capture"]["provider"] == "arxiv"
                and row["source_capture"]["revision"] == dependency
                and re.search(rf"{re.escape(repository)}(?:[\s/.,)\x22]|$)", row["text"])
                for row in rows
            )
            if not linked:
                gaps.append(dict(source=repository, reason="Repository link unavailable in the selected paper revision."))
                continue
        metadata, document = capture(source, store, get)
        url = metadata["retrieved_from"]
        old = old_expedition.get("snapshots", {}).get(url)
        unchanged = old and old["sha256"] == metadata["sha256"]
        metadata = old if unchanged else metadata
        snapshots[url] = metadata
        blocks = None
        passages = source.get("passages", [])
        automatic = not passages
        if automatic:
            if unchanged and old_expedition.get("domain") == brief["domain"]:
                passages = [
                    dict(id=row["id"], section=row["section"], text=row["text"], name=row["section"],
                         anchor=urlsplit(row["origin"]).fragment)
                    for row in prior.values()
                    if row.get("selection") == "extracted" and row["source_capture"] == metadata
                ]
            if not passages:
                blocks = sections(document, source)
                passages = harvest(blocks, source, anchor_topics)
        for passage in passages:
            key = passage["id"]
            excerpt = compact(passage["text"])
            old_row = prior.get(key, {})
            matches = unchanged and old_row.get("text") == excerpt and (
                old_row.get("section"), old_row.get("source_capture")
            ) == (passage["section"], metadata)
            if not matches:
                blocks = sections(document, source) if blocks is None else blocks
                matches = any(passage["section"] == heading and excerpt in compact(text)
                              for heading, text, _ in blocks)
            if not matches:
                gaps.append({"record": key, "source": metadata["canonical"], "section": passage["section"]})
                continue
            anchor = passage.get("anchor")
            origin = metadata["canonical"] + ("#" + quote(anchor, safe="-") if anchor else "")
            rows.append(dict(id=key, title=source["title"], origin=origin, text=excerpt,
                             section=passage["section"], source_capture=metadata,
                             selection="extracted" if automatic else "reviewed"))
            records.append(dict(id=key, source=key, kind="passage", name=passage["name"],
                                aliases=passage.get("aliases", []), dimensions=[], passage=excerpt))
    admitted = {record["id"] for record in records}
    if not admitted:
        raise ValueError("The fetched sources contain no reviewed excerpts. Keep the previous pack.")
    claims = [row for row in brief.get("claims", []) if set(row["evidence"]) <= admitted]
    pack = dict(
        format=1, id=brief["id"], title=brief["title"], primitives=["passage"],
        freshness=dict(label="Reviewed source snapshot", valid_until=None),
        sources=rows, records=records, relations=[], edges=[],
        examples=[dict(question=row["name"], status="answered", expected=[row["id"]])
                  for row in records if sum(other["name"] == row["name"] for other in records) == 1],
        expedition=dict(format=1, domain=brief["domain"], snapshots=snapshots, claims=claims, gaps=gaps),
    )
    if preserve_coverage:
        require_coverage(previous, pack, retain_questions)
    revision = archive(store, pack)
    prior = old_expedition.get("snapshots", {})
    return pack, dict(pack=pack["id"], revision=revision, records=len(records), claims=len(claims),
                      changed=sorted(url for url in prior.keys() | snapshots.keys() if prior.get(url) != snapshots.get(url)),
                      gaps=gaps)


def citation(pack, key):
    row = next(row for row in pack["sources"] if row["id"] == key)
    return dict(
        id=digest([digest(pack), key]), record=key, title=row["title"], origin=row["origin"],
        section=row["section"], passage=row["text"], **row["source_capture"],
    )


def matching_claims(claims, question, diagnostics=None):
    query = norm(question)
    candidates = []
    for row in claims:
        missing = [group for group in row["match"] if not any(norm(term) in query for term in group)]
        exclusions = [term for term in row.get("exclude", []) if norm(term) in query]
        if not missing and not exclusions:
            candidates.append(row)
        elif diagnostics is not None:
            diagnostics.append(dict(id=row["id"], missing_groups=missing, matched_exclusions=exclusions))
    return candidates


def rank_claims(candidates):
    if candidates:
        # A reviewed combination takes priority over a general component guide.
        specificity = max(len(row["match"]) for row in candidates)
        candidates = [row for row in candidates if len(row["match"]) == specificity]
    return candidates


def ask(pack, question, *, trace=False):
    questions = [part.strip() for part in QUESTION_BREAK.split(question) if part.strip()]
    if not questions:
        raise ValueError("Enter a question.")
    reviewed = pack["expedition"]["claims"]
    matches = []
    routes = []
    for part in questions:
        rejected = [] if trace else None
        retrieved = matching_claims(reviewed, part, rejected)
        selected = rank_claims(retrieved)
        route = "reviewed"
        if not selected and matches:
            followup = norm(part).strip()
            previous = matches[-1][1]
            if followup == "where":
                selected = [row for row in previous if row.get("surfaces")]
            elif INSTALL_FOLLOWUP.fullmatch(followup):
                selected = [row for row in previous if row.get("surfaces") and " install " in norm(row["answer"])]
            if selected:
                route = "installation follow-up"
        matches.append((part, selected))
        if trace:
            routes.append(dict(question=part, route=route if selected else "unmatched", retrieved=[
                dict(id=row["id"], specificity=len(row["match"]), evidence=row["evidence"])
                for row in retrieved
            ], rejected=rejected, selected=[row["id"] for row in selected]))
    candidates = list({row["id"]: row for _, selected in matches for row in selected}.values())
    unresolved = [part for part, selected in matches if not selected]
    evidence = dict.fromkeys(k for row in candidates for k in row["evidence"])
    related = []
    for row in pack["sources"]:
        if row.get("selection") == "extracted":
            score = len(words(question) & words(row["section"] + " " + row["text"]))
            if score >= 2:
                related.append((-score, row["id"]))
    excerpts = [citation(pack, key) for _, key in sorted(related)[:3]]
    status = "partial" if candidates and unresolved else "answered" if candidates else "missing"
    summary = " ".join(row["answer"] for row in candidates)
    if unresolved:
        summary = (summary + " " if summary else "") + (
            "The reviewed pack does not establish an answer to the remaining question."
            if candidates else "The reviewed pack does not establish an answer to this question."
        )
    if not candidates and len(questions) == 1:
        lookup = re.fullmatch(r"(?:show me|quote|what does) (.+?)(?: say)?", question.strip(" ?."), re.IGNORECASE)
        if lookup:
            exact = [
                citation(pack, row["id"]) for row in pack["sources"]
                if row.get("selection") == "extracted" and norm(row["section"]) == norm(lookup[1])
            ][:3]
            if exact:
                status, unresolved = "answered", []
                evidence = dict.fromkeys(item["record"] for item in exact)
                summary = "\n\n".join(item["passage"] for item in exact)
                if trace:
                    routes[0]["route"] = "exact section"
    result = dict(
        pack=pack["id"], revision=digest(pack), question=question, status=status,
        summary=summary, unresolved=unresolved,
        surfaces=list(dict.fromkeys(surface for row in candidates for surface in row.get("surfaces", []))),
        claims=[dict(text=row["answer"], evidence=row["evidence"]) for row in candidates],
        citations=[citation(pack, key) for key in evidence],
        related=excerpts if status == "missing" else [],
    )
    if trace:
        result["trace"] = dict(
            evidence=dict(available=[row["id"] for row in pack["sources"]],
                          gaps=pack["expedition"].get("gaps", [])),
            retrieval_and_ranking=routes,
            related_ranked=[dict(record=key, overlap=-score) for score, key in sorted(related)[:3]],
            answer=dict(status=status, evidence=list(evidence), unresolved=unresolved),
        )
    return result


def require_coverage(baseline, candidate, questions=()):
    """Protect the prior reviewed evidence and expected example answers."""
    regressions = []
    for field in ("sources", "records"):
        updated = {row["id"]: row for row in candidate[field]}
        for row in baseline[field]:
            current = updated.get(row["id"], {})
            if field == "sources":
                fields = ("text", "section", "origin")
            else:
                fields = row.keys() - {"aliases"}
                if not set(row.get("aliases", ())) <= set(current.get("aliases", ())):
                    regressions.append(f"aliases for {row['id']}")
            if not current or any(row[key] != current.get(key) for key in fields):
                regressions.append(f"{field} {row['id']}")
    for field in ("primitives", "relations", "edges"):
        if any(row not in candidate[field] for row in baseline.get(field, ())):
            regressions.append(field)
    claims = {row["id"]: row for row in candidate["expedition"]["claims"]}
    for row in baseline["expedition"]["claims"]:
        if claims.get(row["id"]) != row:
            regressions.append(f"claim {row['id']}")
    for case in baseline.get("examples", []):
        if case not in candidate["examples"]:
            regressions.append(f"example {case['question']}")
    for question in questions:
        before, after = ask(baseline, question), ask(candidate, question)
        if before["status"] == "missing":
            raise ValueError(f"The baseline did not answer the retained question: {question}")
        fields = ("status", "summary", "unresolved", "surfaces", "claims")
        prior_records = [row["record"] for row in before["citations"]]
        current_records = [row["record"] for row in after["citations"]]
        if prior_records != current_records or any(before[key] != after[key] for key in fields):
            regressions.append(f"answer to {question}")
    if regressions:
        raise ValueError("Enrichment would change baseline coverage: " + ", ".join(regressions))


def reopen(pack, citation_id):
    for record in pack["records"]:
        item = citation(pack, record["id"])
        if item["id"] == citation_id:
            return item
    raise ValueError("This citation does not belong to the selected pack revision.")


def archived(store, revision):
    if not HASH.fullmatch(revision):
        raise ValueError("Use the full pack revision from the answer.")
    pack = read(Path(store) / "revisions" / f"{revision}.json")
    if digest(pack) != revision:
        raise ValueError("The archived pack does not match its revision.")
    return pack


def resolve_pack(pack_path=None, revision=None, store_path=None):
    if pack_path is not None and store_path is None:
        pack = read(pack_path)
        if revision is not None and digest(pack) != revision:
            raise ValueError("The pack file does not match the requested revision.")
    elif pack_path is None and revision is not None and store_path is not None:
        pack = archived(store_path, revision)
    else:
        raise ValueError("Choose a pack path or an archived revision with its store path.")
    if not isinstance(pack, dict) or pack.get("expedition", {}).get("format") != 1:
        raise ValueError("Choose a wiki-source expedition pack in format 1.")
    return pack


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("scout", "refresh", "enrich"):
        command = sub.add_parser(name)
        command.add_argument("brief", type=Path)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--store", type=Path, default=Path(".wiki-source/packs"))
        if name == "refresh":
            command.add_argument("--changed-only", action="store_true", required=True)
        elif name == "enrich":
            command.add_argument("--baseline", type=Path, required=True)
            command.add_argument("--retain-question", action="append", default=[], help="Replay a known-good question")
        else:
            command.add_argument("--google", action="store_true", help="Return discovery leads using a configured free search project")
    command = sub.add_parser("ask-pack")
    command.add_argument("pack", type=Path)
    command.add_argument("--question", required=True)
    command.add_argument("--trace", action="store_true")
    command = sub.add_parser("open-citation")
    command.add_argument("citation")
    group = command.add_mutually_exclusive_group(required=True)
    group.add_argument("--pack", type=Path)
    group.add_argument("--revision")
    command.add_argument("--store", type=Path, default=Path(".wiki-source/packs"))
    args = parser.parse_args(argv)
    try:
        if args.command == "ask-pack":
            result = ask(resolve_pack(args.pack), args.question, trace=args.trace)
        elif args.command == "open-citation":
            pack = resolve_pack(pack_path=args.pack) if args.pack else resolve_pack(
                revision=args.revision, store_path=args.store,
            )
            result = reopen(pack, args.citation)
        else:
            enriching = args.command == "enrich"
            if enriching and (args.output.exists() or args.output.resolve() == args.baseline.resolve()):
                raise ValueError("Choose a new output path for the enrichment candidate.")
            previous = resolve_pack(args.baseline) if enriching else (
                read(args.output) if args.output.is_file() else None
            )
            brief = read(args.brief)
            if previous and previous["id"] != brief["id"]:
                raise ValueError("Choose an output file for this pack ID.")
            discovery = google_discover(brief["domain"]) if getattr(args, "google", False) else None
            pack, result = build(brief, args.store, previous, preserve_coverage=enriching,
                                 retain_questions=getattr(args, "retain_question", ()))
            if enriching or previous != pack:
                write(args.output, pack, replace=not enriching)
            result["output"] = str(args.output)
            if discovery is not None:
                result["discovery"] = discovery
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
