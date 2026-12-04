import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import wiki_source as w
from reader import passages


class Jobs(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = w.store(Path(self.tmp.name) / "jobs.sqlite")
        self.addCleanup(self.db.close)
        self.spec = dict(
            subject={"id": "Q7156", "label": "FC Barcelona"},
            topics=["stadium", "heroes"],
            export_only=True,
        )
        self.file = Path(self.tmp.name) / "spec.json"
        self.file.write_text(json.dumps(self.spec))
        self.job = self.runjob("start", spec=str(self.file))["job_id"]
        fixture = json.loads((ROOT / "examples/contract-v1.json").read_text())
        self.page = fixture["claims"][0]["source"] | dict(entity="Q7156")
        with (
            patch.object(w, "resolve", return_value=self.page),
            patch.object(
                w,
                "pinned",
                return_value=passages(
                    "<h2 id='Ground'>Ground</h2><table><tr><th>Stadium</th><td>Camp Nou</td></tr></table>"
                ),
            ),
        ):
            self.runjob("read", title="FC Barcelona", offset=0, count=1, find="")
        self.claim = dict(
            subject="Q7156",
            predicate="home_ground",
            value="Camp Nou",
            title="FC Barcelona",
            block=0,
            passage="Stadium | Camp Nou",
            status="accepted",
        )

    def runjob(self, cmd, **kw):
        with self.db:
            return w.run(
                self.db, SimpleNamespace(job=getattr(self, "job", None), cmd=cmd, **kw)
            )

    def topic(self, name, claims, gaps):
        self.file.write_text(json.dumps(dict(claims=claims, gaps=gaps)))
        return self.runjob("record", topic=name, proposal=str(self.file))

    def test_restart_repeat_keep_pinned_undo(self):
        self.topic("stadium", [self.claim], [])
        self.assertEqual(self.runjob("resume")["receipt"]["pending"], ["heroes"])
        with self.assertRaises(ValueError):
            self.runjob("finish")
        self.topic("heroes", [], ["Ranking not supported"])
        self.assertEqual(self.runjob("finish")["claims"], 1)
        self.assertEqual(self.runjob("finish")["claims"], 1)
        out = str(self.file)
        self.runjob("export", output=out)
        b = json.loads(self.file.read_text())
        self.assertEqual(b["claims"][0]["source"]["section"], "Ground")
        self.assertEqual(self.runjob("diff", previous=self.job)["added"], [])
        self.runjob("undo")
        with self.assertRaises(ValueError):
            self.runjob("finish")

    def test_passage_and_object_validation(self):
        for bad in (
            {"passage": "invented"},
            {"object": "Q1"},
            {"block": -1},
            {"status": "probably"},
        ):
            with self.assertRaises(ValueError):
                self.topic("stadium", [self.claim | bad], [])
        self.assertEqual(len(self.runjob("resume")["receipt"]["pending"]), 2)

    def test_review_is_recorded_separately(self):
        self.topic("stadium", [self.claim | dict(status="review")], [])
        self.topic("heroes", [], ["Unverified"])
        self.runjob("finish")
        self.runjob("review", index=0, decision="accept")
        self.assertEqual(self.runjob("status")["decisions"], {0: "accept"})

    def test_unsupported_project_version(self):
        p = Path(self.tmp.name) / ".wiki-source.json"
        p.write_text('{"schema_version":2}')
        with self.assertRaises(ValueError):
            w.config(p.parent)

    def test_cache_hits_existing_revision(self):
        with patch.object(w, "resolve", side_effect=AssertionError("network")):
            self.assertEqual(
                self.runjob(
                    "read", title="FC Barcelona", offset=0, count=1, find="stadium"
                )["total"],
                1,
            )

    def test_install_and_remove_without_affecting_jobs(self):
        env = dict(os.environ, CODEX_HOME=self.tmp.name)
        for extra in ([], [], ["--uninstall"]):
            subprocess.run(
                [sys.executable, str(ROOT / "install.py"), *extra],
                check=True,
                env=env,
                stdout=subprocess.DEVNULL,
            )
        self.assertFalse((Path(self.tmp.name) / "skills/wiki-source").is_symlink())
