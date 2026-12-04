"""Run a live general-domain export using only wiki-source and the standard library."""

import argparse
import json
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from wiki_source import store, read_page, record, bundle, VERSION
from tempfile import TemporaryDirectory


def export(target):
    with TemporaryDirectory() as work, store(Path(work) / "jobs.sqlite") as db:
        job = uuid4().hex
        title = "Sagrada Família"
        page, blocks = read_page(db, job, title, "en")
        topics = {
            "architects": ("Architects", "designed_by"),
            "construction_start": ("Groundbreaking", "construction_started"),
            "location": ("Location", "located_in"),
        }
        spec = dict(
            subject=dict(id=page["entity"], label=page["title"]),
            topics=list(topics),
            limits={},
        )
        for topic, (label, predicate) in topics.items():
            hits = [
                (i, block["text"])
                for i, block in enumerate(blocks)
                if block["text"].startswith(label + " | ")
            ]
            claims = []
            if len(hits) == 1:
                i, text = hits[0]
                claims.append(
                    dict(
                        subject=page["entity"],
                        predicate=predicate,
                        value=text.split(" | ", 1)[1],
                        title=title,
                        block=i,
                        passage=text,
                        status="accepted",
                    )
                )
            record(
                db,
                job,
                spec,
                topic,
                dict(
                    claims=claims,
                    gaps=[]
                    if claims
                    else ["Expected infobox field is missing or ambiguous."],
                ),
            )
        result = bundle(db, job, spec)
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print(
            json.dumps(
                dict(
                    output=str(target),
                    subject=spec["subject"],
                    claims=len(result["claims"]),
                    gaps=result["gaps"],
                    revision=page["revision"],
                )
            )
        )
        return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    export(p.parse_args().output)
