import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from source_drift import compare


class SourceDriftTest(unittest.TestCase):
    def test_receipts_bind_both_revisions_and_detect_damage(self):
        before=(Path(__file__).resolve().parents[1]/"examples/ragas.pack.json").read_bytes()
        self.assertEqual(compare(before,before)["changes"],[])
        pack=json.loads(before)
        original=copy.deepcopy(pack["sources"])
        pack["sources"][0]["text"]+=" (changed)"
        pack["sources"][1]["source_capture"]["revision"]="different"
        del pack["sources"][2]
        after = json.dumps(pack).encode()
        required = [s["id"] for s in original]
        report=compare(before,after,required)
        self.assertEqual(report, compare(before,after,reversed(required)))
        self.assertNotEqual(report["before_sha256"],report["after_sha256"])
        self.assertEqual({r["source"]:r["kind"] for r in report["changes"]},
                         {s["id"]:kind for s,kind in zip(original,["changed","changed","removed"])})
        self.assertEqual({r["source"]:r["changed_fields"] for r in report["changes"]},
                         {original[0]["id"]: ["passage_sha256"], original[1]["id"]: ["revision"],
                          original[2]["id"]: []})
        self.assertEqual(report["missing_required_sources"], [original[2]["id"]])
        pack["sources"].append(pack["sources"][0])
        with self.assertRaises(ValueError):
            compare(before,json.dumps(pack).encode())
