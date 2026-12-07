#!/usr/bin/env python3
"""CLI used by the wiki-source Codex skill. No third-party dependencies."""

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from urllib.parse import quote, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
from urllib.error import HTTPError
from uuid import uuid4
from primary import primary_source
from reader import VERSION, fetch, resolve, pinned

SCHEMA = 1


def payload(path):
    return json.loads(sys.stdin.read() if path == "-" else Path(path).read_text())


def config(folder):
    for directory in [folder, *folder.parents]:
        file = directory / ".wiki-source.json"
        if file.is_file():
            cfg = json.loads(file.read_text())
            if (
                cfg.get("schema_version") != SCHEMA
                or cfg.get("skill_release") != VERSION
            ):
                raise ValueError(
                    "Incompatible project configuration; check the pinned skill release."
                )
            return cfg
        if (directory / ".git").exists():
            break
    return {}


class RefuseRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Local adapter redirected the request")


def api(base, project, suffix, data):
    parsed = urlsplit(base)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
        or parsed.username
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Configure a loopback Football-AI adapter URL.")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", project):
        raise ValueError("Invalid project name")
    url = base.rstrip("/") + "/api/projects/" + project + "/wiki-bundles" + suffix
    req = Request(url, json.dumps(data).encode(), {"Content-Type": "application/json"})
    try:
        with build_opener(ProxyHandler({}), RefuseRedirect()).open(
            req, timeout=60
        ) as res:
            return json.load(res)
    except HTTPError as exc:
        raise ValueError(
            f"Adapter HTTP {exc.code}: " + exc.read(1000).decode(errors="replace")
        ) from exc


def store(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.executescript("""
    create table if not exists jobs(id text primary key, spec text, state text, bundle text);
    create table if not exists pages(language text, pageid integer, revision integer, data text,
        primary key(language,pageid,revision));
    create table if not exists reads(job text,title text,page text,primary key(job,title));
    create table if not exists primary_reads(job text, id text, metadata text, document text, primary key(job,id));
    create table if not exists topics(job text,topic text,data text,primary key(job,topic));
    create table if not exists decisions(job text,idx integer,decision text,primary key(job,idx));
    """)
    return db


def read_page(db, job, title, language):
    saved = db.execute(
        "select page from reads where job=? and title=?", (job, title)
    ).fetchone()
    page = json.loads(saved[0]) if saved else resolve(title, language)
    k = (language, page["pageid"], page["revision"])
    cached = db.execute(
        "select data from pages where language=? and pageid=? and revision=?", k
    ).fetchone()
    blocks = json.loads(cached[0]) if cached else pinned(page)
    with db:
        db.execute(
            "insert or ignore into pages values(?,?,?,?)", (*k, json.dumps(blocks))
        )
        db.execute(
            "insert or ignore into reads values(?,?,?)", (job, title, json.dumps(page))
        )
    return page, blocks


def evidence(db, job, title, index, passage):
    item = db.execute(
        "select page from reads where job=? and title=?", (job, title)
    ).fetchone()
    if not item:
        raise ValueError("Read the pinned page before recording a claim")
    page = json.loads(item[0])
    blocks = json.loads(
        db.execute(
            "select data from pages where language=? and pageid=? and revision=?",
            (page["language"], page["pageid"], page["revision"]),
        ).fetchone()[0]
    )
    if type(index) != int or not 0 <= index < len(blocks):
        raise ValueError("Unknown passage index")
    block = blocks[index]
    if not passage or passage not in block["text"]:
        raise ValueError("Passage must match the pinned source exactly")
    result = dict(
        page,
        origin_group=f"wikipedia:{page['language']}:{page['pageid']}",
        section=block["section"],
        location={k:block[k] for k in ("path","anchor","table") if k in block},
        passage=passage,
        url=page["url"] + ("#" + quote(block["anchor"]) if block["anchor"] else ""),
    )
    result.pop("entity")
    return result


def record(db, job, spec, topic, proposal):
    if topic not in spec["topics"]:
        raise ValueError("Topic outside this job")
    entities = {e["id"]: e["label"] for e in proposal.get("entities", [])}
    entities[spec["subject"]["id"]] = spec["subject"]["label"]
    # Aliases come from separately identified destination entities in this job.
    aliases = {}
    for entity in proposal.get("entities", []):
        for label in [entity["label"], *entity.get("aliases", [])]:
            aliases.setdefault(" ".join(label.casefold().split()), set()).add(entity["id"])
    target_gaps = []
    claims = []
    for c in proposal.get("claims", []):
        if c["subject"] not in entities or (
            c.get("object") and c["object"] not in entities
        ):
            raise ValueError("Undeclared claim entity")
        if (
            not re.fullmatch("[a-z][a-z0-9_]*", c["predicate"])
            or not isinstance(c["value"], str)
            or not c["value"].strip()
        ):
            raise ValueError("Invalid predicate or value")
        status = c["status"]
        if status not in ("accepted", "review"):
            raise ValueError("Unknown publication status")
        if "primary" in c:
            row = db.execute("select metadata,document from primary_reads where job=? and id=?",
                             (job, c["primary"])).fetchone()
            if not row:
                raise ValueError("Save the primary document before recording its excerpt")
            s = primary_source(json.loads(row[0]), c["passage"], row[1])
        else:
            s = evidence(db, job, c["title"], c["block"], c["passage"])
        target = c.get("target_label")
        object_id = c.get("object")
        if target is not None:
            if not isinstance(target, str) or not target.strip() or not re.search(
                r"(?<!\w)" + re.escape(target) + r"(?!\w)", s["passage"], re.I
            ):
                raise ValueError("Target label must occur in the pinned passage")
            candidates = aliases.get(" ".join(target.casefold().split()), set())
            if object_id and object_id not in candidates:
                raise ValueError("Explicit identity disagrees with the target label")
            if not object_id and len(candidates) == 1:
                object_id = next(iter(candidates))
            if not object_id:
                status = "review"
                choices = ", ".join(sorted(candidates)) or "no mapped identity"
                target_gaps.append(f"{target} ({choices})")
        if re.search(
            r"\b(greatest|worst|best ever|all.time hero|legendary)\b",
            c["value"] + " " + s["passage"],
            re.I,
        ):
            status = "review"
        claims.append(
            dict(
                subject=c["subject"],
                predicate=c["predicate"],
                value=c["value"],
                object=object_id,
                topic=topic,
                status=status,
                source=s,
                valid_at=c.get("valid_at"),
            )
        )
    if any(
        not re.fullmatch(r"(?:Q[1-9]\d*|wp:[a-z][a-z0-9-]{0,19}:[1-9]\d*|history:[a-z0-9-]{1,64})", k)
        or not isinstance(v, str)
        or not v.strip()
        for k, v in entities.items()
    ):
        raise ValueError("Expected nonempty namespace-qualified entity IDs and labels")
    gaps = [
        {"topic": topic, "reason": x}
        for x in [*proposal.get("gaps", []), *target_gaps]
        if isinstance(x, str) and x.strip()
    ]
    if not claims and not gaps:
        raise ValueError("Record evidence or an explicit gap")
    if len(claims) > spec["limits"].get(topic, 500):
        raise ValueError("Topic limit exceeded")
    result = dict(
        entities=[dict(id=e["id"], label=e["label"], aliases=e.get("aliases", []))
                  for e in proposal.get("entities", [])] + [spec["subject"]],
        claims=claims,
        gaps=gaps,
    )
    db.execute(
        "insert or replace into topics values(?,?,?)", (job, topic, json.dumps(result))
    )
    return dict(topic=topic, claims=len(claims), gaps=gaps)


def bundle(db, job, spec):
    rows = dict(db.execute("select topic,data from topics where job=?", (job,)))
    missing = set(spec["topics"]) - rows.keys()
    if missing:
        raise ValueError("Unfinished topics: " + ", ".join(sorted(missing)))
    entities = {spec["subject"]["id"]: spec["subject"]["label"]}
    entity_aliases = {}
    claims, gaps = [], []
    for name in spec["topics"]:
        part = json.loads(rows[name])
        entities.update((e["id"], e["label"]) for e in part["entities"])
        for entity in part["entities"]:
            entity_aliases.setdefault(entity["id"], set()).update(entity.get("aliases", []))
        claims.extend(part["claims"])
        gaps.extend(part["gaps"])
    mixed = any(c["source"].get("type") == "primary" for c in claims) or any(
        k.startswith("history:") for k in entities)
    if mixed:
        for claim in claims:
            claim["source"].setdefault("type", "wikipedia")
    return dict(
        schema_version=2 if mixed else 1,
        job_id=job,
        subject=spec["subject"],
        destination=spec.get("destination"),
        topics=spec["topics"],
        entities=[dict(id=k, label=v, **({"aliases": sorted(entity_aliases[k])} if entity_aliases.get(k) else {})) for k, v in entities.items()],
        claims=claims,
        gaps=gaps,
        extractor_version=VERSION,
    )


def receipt(db, job, spec, state, b):
    done = [r[0] for r in db.execute("select topic from topics where job=?", (job,))]
    return dict(
        job_id=job,
        state=state,
        subject=spec["subject"],
        destination=spec.get("destination") or "portable export",
        pending=[t for t in spec["topics"] if t not in done],
        recorded=done,
        claims=len(b["claims"]) if b else None,
        counts={
            t: {
                k: sum(c["topic"] == t and c["status"] == k for c in b["claims"])
                for k in ("accepted", "review")
            }
            for t in spec["topics"]
        }
        if b
        else {},
        revisions=sorted({c["source"]["url"].split("#")[0] for c in b["claims"]})
        if b
        else [],
        review=[i for i, c in enumerate(b["claims"]) if c["status"] == "review"]
        if b
        else [],
        gaps=b["gaps"] if b else [],
        decisions=dict(
            db.execute("select idx,decision from decisions where job=?", (job,))
        ),
    )


def run(db, a):
    if a.cmd == "discover":
        result = fetch(
            a.language,
            action="query",
            list="search",
            srsearch=a.query,
            srlimit=6,
            srnamespace=0,
            srprop="",
        )
        return result["query"]["search"]
    if a.cmd == "identify":
        return resolve(a.title, a.language)
    if a.cmd in ("preview", "start"):
        cfg = config(Path.cwd())
        spec = payload(a.spec)
        subject = spec["subject"]
        if (
            not isinstance(subject, dict)
            or not re.fullmatch(
                r"(Q[1-9]\d*|wp:[a-z][a-z0-9-]{0,19}:[1-9]\d*)", subject.get("id", "")
            )
            or not subject.get("label", "").strip()
        ):
            raise ValueError("Resolve the exact subject with identify before starting")
        topics = spec["topics"]
        if (
            not topics
            or len(set(topics)) != len(topics)
            or any(not isinstance(t, str) or not t for t in topics)
        ):
            raise ValueError("Expected a nonempty unique topic list")
        spec.setdefault("language", "en")
        spec.setdefault("limits", {})
        if any(type(v) != int or not 1 <= v <= 500 for v in spec["limits"].values()):
            raise ValueError("Invalid topic limit")
        dest = spec.get("destination")
        if dest and not cfg:
            raise ValueError("Football destination requires project configuration")
        if cfg and not dest and not spec.get("export_only"):
            raise ValueError("Choose a football destination or export_only")
        if dest:
            dest.setdefault("project", cfg["project"])
            spec["api"] = cfg["api"]
        spec["extractor_version"] = VERSION
        if a.cmd == "preview":
            return spec
        if dest:
            result = api(
                spec["api"],
                dest["project"],
                "/resolve-club",
                {k: v for k, v in dest.items() if k != "project"},
            )
            spec["destination"] = result["destination"]
            spec["provider_receipt"] = {
                k: v for k, v in result.items() if k != "destination"
            }
        job = uuid4().hex
        db.execute(
            "insert into jobs values(?,?,?,null)", (job, json.dumps(spec), "collecting")
        )
        return dict(
            receipt(db, job, spec, "collecting", None),
            provider_receipt=spec.get("provider_receipt"),
        )
    if a.cmd == "status" and not a.job:
        return [
            dict(job_id=j, state=s, subject=json.loads(p)["subject"])
            for j, s, p in db.execute(
                "select id,state,spec from jobs order by rowid desc"
            )
        ]
    if a.cmd in ("record", "finish"):
        db.execute("begin immediate")
    row = db.execute(
        "select spec,state,bundle from jobs where id=?", (a.job,)
    ).fetchone()
    if not row:
        raise ValueError("Job not found in this store")
    spec, state, raw = row
    spec = json.loads(spec)
    b = json.loads(raw) if raw else None
    job = a.job
    dest = spec.get("destination")
    if a.cmd == "status":
        return receipt(db, job, spec, state, b)
    if a.cmd == "resume":
        return dict(
            receipt=receipt(db, job, spec, state, b),
            original_request=spec,
            pages=[
                r[0] for r in db.execute("select title from reads where job=?", (job,))
            ],
        )
    if a.cmd in ("read", "read-primary", "record") and state != "collecting":
        raise ValueError("Finished job is immutable; start a refresh job")
    if a.cmd == "read-primary":
        metadata = payload(a.metadata)
        document = Path(a.document).read_text(encoding="utf-8")
        if not document.strip() or len(document) > 5_000_000:
            raise ValueError("Provide a nonempty text capture up to 5 MB")
        primary_source(metadata, document.strip()[:1], document)
        capture = hashlib.sha256(json.dumps([metadata, document], sort_keys=True).encode()).hexdigest()
        db.execute("insert or ignore into primary_reads values(?,?,?,?)",
                   (job, capture, json.dumps(metadata), document))
        return dict(primary=capture, publisher=metadata["publisher"], url=metadata["url"])
    if a.cmd == "read":
        if not 1 <= a.count <= 100 or a.offset < 0:
            raise ValueError("Use count 1–100 and a nonnegative offset")
        page, blocks = read_page(db, job, a.title, spec["language"])
        hits = [
            dict(index=i, **block)
            for i, block in enumerate(blocks)
            if a.find.casefold() in (block["section"] + " " + block["text"]).casefold()
        ]
        return dict(
            page=page, total=len(hits), blocks=hits[a.offset : a.offset + a.count]
        )
    if a.cmd == "record":
        return record(db, job, spec, a.topic, payload(a.proposal))
    if a.cmd == "finish":
        if state == "undone":
            raise ValueError("Job was undone")
        if not b:
            b = bundle(db, job, spec)
            db.execute(
                "update jobs set state='prepared',bundle=? where id=?",
                (json.dumps(b), job),
            )
            db.commit()
        if state != "published" and dest:
            api(spec["api"], dest["project"], "", b)
        db.execute("update jobs set state='published' where id=?", (job,))
        return receipt(db, job, spec, "published", b)
    if not b:
        raise ValueError("Finish the job first")
    if a.cmd == "diff":
        earlier = db.execute(
            "select bundle from jobs where id=?", (a.previous,)
        ).fetchone()
        if not earlier or not earlier[0]:
            raise ValueError("Previous finished job not found")
        old = json.loads(earlier[0])
        if old["subject"] != b["subject"] or old["destination"] != b["destination"]:
            raise ValueError("Choose two jobs with the same subject and destination")

        def signatures(data):
            return {
                (
                    c["topic"],
                    c["subject"],
                    c["predicate"],
                    c["value"],
                    c["object"] or "",
                )
                for c in data["claims"]
            }

        before, after = signatures(old), signatures(b)
        return dict(
            added=sorted(after - before),
            unchanged=len(before & after),
            absent_in_new_observation=sorted(before - after),
            gaps=b["gaps"],
        )
    if a.cmd == "export":
        if state == "undone":
            raise ValueError("Undone job cannot be exported as active")
        target = Path(a.output)
        target.write_text(json.dumps(b, ensure_ascii=False, indent=2) + "\n")
        target.with_name(target.name + ".receipt.json").write_text(
            json.dumps(receipt(db, job, spec, state, b), indent=2) + "\n"
        )
        return dict(
            bundle=str(target.resolve()),
            sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
        )
    if a.cmd == "review":
        if a.index is None:
            return [
                dict(index=i, **c)
                for i, c in enumerate(b["claims"])
                if c["status"] == "review"
            ]
        if (
            state != "published"
            or not a.decision
            or not 0 <= a.index < len(b["claims"])
            or b["claims"][a.index]["status"] != "review"
        ):
            raise ValueError("Invalid review decision")
        if dest:
            api(
                spec["api"],
                dest["project"],
                f"/{job}/review",
                dict(index=a.index, decision=a.decision),
            )
        db.execute(
            "insert or replace into decisions values(?,?,?)", (job, a.index, a.decision)
        )
        return dict(index=a.index, decision=a.decision)
    if a.cmd == "undo":
        if dest and state != "undone":
            api(spec["api"], dest["project"], f"/{job}/undo", {})
        db.execute("update jobs set state='undone' where id=?", (job,))
        return dict(job_id=job, state="undone")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--store",
        default=os.environ.get(
            "WIKI_SOURCE_STORE",
            str(Path.home() / ".local/share/wiki-source/jobs.sqlite"),
        ),
    )
    subs = p.add_subparsers(dest="cmd", required=True)
    for name in [
        "discover",
        "identify",
        "preview",
        "start",
        "status",
        "resume",
        "read",
        "record",
        "read-primary",
        "finish",
        "export",
        "diff",
        "review",
        "undo",
    ]:
        s = subs.add_parser(name)
        if name in ("discover", "identify"):
            s.add_argument("query" if name == "discover" else "title")
            s.add_argument("--language", default="en")
            continue
        if name in ("preview", "start"):
            s.add_argument("spec")
            continue
        s.add_argument("job", nargs="?" if name == "status" else None)
        if name == "read":
            s.add_argument("title")
            s.add_argument("--find", default="")
            s.add_argument("--offset", type=int, default=0)
            s.add_argument("--count", type=int, default=12)
        if name == "read-primary":
            s.add_argument("metadata")
            s.add_argument("document")
        if name == "record":
            s.add_argument("topic")
            s.add_argument("proposal")
        if name == "diff":
            s.add_argument("previous")
        if name == "export":
            s.add_argument("output")
        if name == "review":
            s.add_argument("--index", type=int)
            s.add_argument("--decision", choices=["accept", "reject"])
    a = p.parse_args()
    try:
        with (
            closing(
                sqlite3.connect(":memory:")
                if a.cmd in ("preview", "discover", "identify")
                else store(Path(a.store))
            ) as db,
            db,
        ):
            print(json.dumps(run(db, a), ensure_ascii=False, indent=2))
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as exc:
        p.exit(1, f"wiki-source: {exc}\n")


if __name__ == "__main__":
    main()
