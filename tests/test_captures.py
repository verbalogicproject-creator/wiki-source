from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from hashlib import sha256
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from captures import archive_source, capture, identity, lookup_passages


class CaptureTests(unittest.TestCase):
    def test_shared_reads_are_immutable_within_an_edition(self):
        with tempfile.TemporaryDirectory() as root:
            calls = []

            def request(url):
                calls.append(url)
                return "club history"

            url = "https://example.org/archive"
            with ThreadPoolExecutor(max_workers=3) as pool:
                results = list(
                    pool.map(lambda _: capture(root, "final", url, request), range(3))
                )
            self.assertEqual(calls, [url])
            self.assertEqual(len(set(results)), 1)

    def test_hash_mismatch_does_not_pin_the_wrong_document(self):
        expected = sha256(b"reviewed document").hexdigest()
        url = "https://example.org/pinned"
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, "changed since review"):
                capture(root, "one", url, lambda _: "different", expected_sha256=expected)

            saved = capture(root, "one", url, lambda _: "reviewed document", expected_sha256=expected)
            self.assertEqual(saved[1], "reviewed document")
            self.assertEqual(capture(root, "one", url, expected_sha256=expected), saved)
            with self.assertRaisesRegex(ValueError, "changed since review"):
                capture(root, "one", url, expected_sha256="0" * 64)

    def test_openfootball_requires_original_date_and_both_clubs_at_a_commit(self):
        commit = "a" * 40
        row = dict(
            kind="openfootball",
            title="Cup",
            publisher="OpenFootball",
            language="en",
            url=f"https://raw.githubusercontent.com/openfootball/football.json/{commit}/2026-27/it.1.json",
            match=dict(date="2026-09-08", team1="North", team2="South"),
        )
        doc = '{"matches":[{"date":"2026-09-08","team1":"North","team2":"South","score":{"ft":[3,1]}}]}'
        with patch("captures.capture", return_value=("2026-12-06T00:00:00Z", doc)):
            source = archive_source("unused", "one", row, [])
            self.assertEqual(source["revision"], commit)
            self.assertEqual(source["language"], "en")
            with self.assertRaises(ValueError):
                archive_source(
                    "unused",
                    "one",
                    {**row, "match": {**row["match"], "team2": "East"}},
                    [],
                )
            with self.assertRaises(ValueError):
                archive_source(
                    "unused",
                    "one",
                    {**row, "url": row["url"].replace(commit, "master")},
                    [],
                )

    def test_identity_requires_both_reviewed_sitelinks(self):
        import json

        source = {
            "entities": {
                "Q25": {
                    "id": "Q25",
                    "lastrevid": 56,
                    "sitelinks": {
                        "enwiki": {"title": "Racing"},
                        "eswiki": {"title": "Otro Racing"},
                    },
                }
            }
        }
        with patch(
            "captures.capture",
            return_value=("2026-12-06T00:00:00Z", json.dumps(source)),
        ):
            with self.assertRaisesRegex(ValueError, "es title"):
                identity(
                    "unused",
                    "edition",
                    {"entity": "Q25", "titles": {"en": "Racing", "es": "Real Racing"}},
                    ["en", "es"],
                )

    def test_lookup_restricts_results_to_the_frozen_evidence_pool(self):
        corpus = [
            dict(id="first", text="North lifted the cup."),
            dict(id="later", text="Another final at Wembley."),
        ]
        self.assertEqual(lookup_passages(corpus, "Wembley", 1), [corpus[1]])
        self.assertEqual(lookup_passages(corpus, "unrelated"), [])
        with self.assertRaises(ValueError):
            lookup_passages(corpus, "final", 20)


if __name__ == "__main__":
    unittest.main()
