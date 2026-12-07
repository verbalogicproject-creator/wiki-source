"""Diff source evidence in two saved expedition packs without modifying either."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inventory(pack):
    result = {}
    for source in pack["sources"]:
        key = source["id"]
        if key in result or not key:
            raise ValueError(f"Ambiguous source ID {key!r}")
        captured = source.get("source_capture", {})
        text = source["text"]
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"Missing passage for {key}")
        fields = source.get("fields")
        result[key] = dict(origin=source["origin"], passage_sha256=sha(text.encode()),
                           fields_sha256=(sha(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode())
                                          if fields is not None else None),
                           section=source.get("section"), revision=captured.get("revision"),
                           document_sha256=captured.get("sha256"), canonical=captured.get("canonical"),
                           attribution=source.get("attribution", captured.get("attribution")),
                           license=source.get("license", captured.get("license")))
    return result


def compare(before, after, required_sources=()):
    a, b = json.loads(before), json.loads(after)
    if not a.get("id") or a["id"] != b.get("id"):
        raise ValueError("Compare revisions of the same pack")
    old, new = inventory(a), inventory(b)
    changes = []
    for key in sorted(old.keys() | new.keys()):
        left, right = old.get(key), new.get(key)
        if left != right:
            kind = "added" if left is None else "removed" if right is None else "changed"
            changed = sorted(field for field in left if left[field] != right[field]) if kind == "changed" else []
            changes.append(dict(source=key,kind=kind,before=left,after=right,changed_fields=changed))
    def coverage(doc):
        return dict(provenance=doc.get("provenance"), gaps=doc.get("expedition", {}).get("gaps", []),
                    license=doc.get("license"), redistribution=doc.get("redistribution"))

    def edges(doc):
        return Counter(json.dumps(row,sort_keys=True) for row in doc.get("edges", []))

    left, right = edges(a), edges(b)
    return dict(pack=a["id"],before_sha256=sha(before),after_sha256=sha(after),changes=changes,
                removed_edges=[json.loads(row) for row in sorted((left-right).elements())],
                added_edges=[json.loads(row) for row in sorted((right-left).elements())],
                missing_required_sources=sorted(set(required_sources) - new.keys()),
                before_coverage=coverage(a),after_coverage=coverage(b))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--require-source", action="append", default=[], metavar="ID",
                        help="Require this source ID in the updated pack (repeatable)")
    args = parser.parse_args()
    report = compare(args.before.read_bytes(), args.after.read_bytes(), args.require_source)
    print(json.dumps(report, indent=2))
    raise SystemExit(bool(report["missing_required_sources"]))
