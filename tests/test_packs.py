from copy import deepcopy
from contextlib import redirect_stderr, redirect_stdout
from functools import partial
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import packs


def mcp_exchange(requests, pack=None):
    command = [sys.executable, str(ROOT / "scripts" / "pack_mcp.py")]
    if pack is not None:
        command.extend(("--pack", str(pack)))
    process = subprocess.run(
        command, input="\n".join(json.dumps(request) for request in requests) + "\n",
        text=True, capture_output=True, check=True, timeout=15,
    )
    if process.stderr:
        raise AssertionError(process.stderr)
    return [json.loads(line) for line in process.stdout.splitlines()]


def mcp_call(request_id, name, **arguments):
    return dict(jsonrpc="2.0", id=request_id, method="tools/call", params=dict(name=name, arguments=arguments))


class PackTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = Path(temporary.name)
        self.brief = packs.read(ROOT / "examples" / "codex-extensions.brief.json")
        self.brief["sources"] = self.brief["sources"][:2]
        self.brief["claims"] = [
            row for row in self.brief["claims"] if row["id"] in ("create-skill", "create-hook")
        ]
        self.documents = {
            source["url"]: "\n\n".join(
                "# " + row["section"] + "\n\n" + row["text"] for row in source["passages"]
            )
            for source in self.brief["sources"]
        }

    def build(self, previous=None, store=None):
        return packs.build(self.brief, store or self.store, previous, get=self.documents.__getitem__)

    def test_refresh_skips_unchanged_extraction_and_archives_copied_prior(self):
        original, _ = self.build()
        url = self.brief["sources"][1]["url"]
        old = packs.ask(original, "How do I create a hook?")
        old_citation = old["citations"][0]
        self.documents[url] = self.documents[url].replace("| Trusted project", "| Workspace")
        clean = self.store / "new-import"
        with patch.object(packs, "sections", wraps=packs.sections) as sections:
            latest, result = self.build(original, clean)
            self.assertEqual(sections.call_count, 1)
        self.assertEqual(result["changed"], [url])
        self.assertEqual(result["gaps"][0]["record"], "hook-location")
        self.assertEqual(packs.ask(latest, "How do I create a hook?")["status"], "missing")
        with self.assertRaises(ValueError):
            packs.reopen(latest, old_citation["id"])
        historical = packs.archived(clean, old["revision"])
        self.assertEqual(packs.reopen(historical, old_citation["id"]), old_citation)
        current_path = self.store / "current.json"
        packs.write(current_path, latest)
        responses = mcp_exchange([
            mcp_call(1, "open-citation", citation_id=old_citation["id"], revision=old["revision"], store_path=str(clean)),
            mcp_call(2, "open-citation", citation_id=old_citation["id"], pack_path=str(current_path)),
            mcp_call(3, "ask-pack", question=old["question"], revision=old["revision"], store_path=str(clean)),
        ])
        self.assertEqual(responses[0]["result"]["structuredContent"], old_citation)
        self.assertTrue(responses[1]["result"]["isError"])
        self.assertEqual(responses[2]["result"]["structuredContent"], old)
        repeated, receipt = self.build(latest, clean)
        self.assertEqual(repeated, latest)
        self.assertEqual(receipt["changed"], [])
        self.assertEqual(len(list((clean / "revisions").glob("*.json"))), 2)

    def test_enrichment_keeps_prior_claims_and_replays_known_good_questions(self):
        baseline, _ = self.build()
        question = "How do I create a hook?"
        added = deepcopy(self.brief["claims"][0])
        added.update(id="hook-trust", match=[["explain"], ["trusted"], ["hooks"]])
        self.brief["claims"].append(added)
        candidate, result = packs.build(
            self.brief, self.store, baseline, get=self.documents.__getitem__,
            preserve_coverage=True, retain_questions=[question],
        )
        self.assertEqual(result["claims"], 3)
        self.assertEqual(packs.ask(candidate, question)["summary"], packs.ask(baseline, question)["summary"])
        added.update(answer="An unrelated answer", match=[["create"], ["hook"], ["how"]])
        with self.assertRaisesRegex(ValueError, "answer to How do I create a hook"):
            packs.build(self.brief, self.store, baseline, get=self.documents.__getitem__,
                        preserve_coverage=True, retain_questions=[question])
        self.brief["claims"] = self.brief["claims"][:1]
        with self.assertRaisesRegex(ValueError, "claim create-hook"):
            packs.build(self.brief, self.store, baseline, get=self.documents.__getitem__, preserve_coverage=True)
        self.assertEqual(packs.archived(self.store, packs.digest(baseline)), baseline)
        self.assertEqual(len(list((self.store / "revisions").glob("*.json"))), 2)

    def test_enrichment_cli_writes_candidate_and_protects_existing_output(self):
        baseline, _ = self.build()
        brief, current, candidate = (self.store / name for name in ("brief.json", "current.json", "candidate.json"))
        packs.write(brief, self.brief)
        packs.write(current, baseline)
        args = ["enrich", str(brief), "--baseline", str(current), "--output", str(candidate),
                "--store", str(self.store)]
        with patch.object(packs, "build", partial(packs.build, get=self.documents.__getitem__)), redirect_stdout(io.StringIO()):
            self.assertEqual(packs.main(args), 0)
        self.assertEqual(packs.read(candidate), baseline)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            packs.main(args)
        with self.assertRaises(FileExistsError):
            packs.write(candidate, {}, replace=False)
        self.assertEqual(packs.read(candidate), baseline)
        self.assertEqual(packs.read(current), baseline)

    def test_mcp_fixed_pack_resolves_install_followup_and_leaves_account_gap(self):
        path = ROOT / "examples" / "codex-extensions.pack.json"
        pack = packs.read(path)
        question = (
            "Can our documentation team ship a reusable skill and MCP connector together, "
            "and where can teammates install it? What is our department's renewal date?"
        )
        supported = packs.ask(pack, question.partition(",")[0] + "?")
        revision, citation = supported["revision"], supported["citations"][0]
        initialize = dict(jsonrpc="2.0", id=1, method="initialize", params={"protocolVersion": "2025-06-18"})
        responses = mcp_exchange([
            initialize, dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=2, method="tools/list"),
            mcp_call(3, "ask-pack", question=question, trace=True),
            mcp_call(4, "open-citation", citation_id=citation["id"], revision=revision),
            mcp_call(5, "open-citation", citation_id=citation["id"], revision="0" * 64),
            mcp_call(6, "ask-pack", question=question, pack_path=str(path)),
            mcp_call(7, "ask-pack", question="Where can teammates install it?"),
        ], pack=path)
        self.assertEqual([response["id"] for response in responses], list(range(1, 8)))
        self.assertEqual(responses[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual({tool["name"] for tool in responses[1]["result"]["tools"]}, {"ask-pack", "open-citation"})
        answer = responses[2]["result"]["structuredContent"]
        self.assertEqual(answer["status"], "partial")
        self.assertEqual(answer["unresolved"], ["What is our department's renewal date"])
        self.assertEqual(answer["citations"], supported["citations"])
        self.assertEqual(answer["surfaces"], ["ChatGPT desktop app", "Codex CLI"])
        self.assertEqual([row["route"] for row in answer["trace"]["retrieval_and_ranking"]],
                         ["reviewed", "installation follow-up", "unmatched"])
        self.assertEqual(responses[3]["result"]["structuredContent"], citation)
        self.assertTrue(responses[4]["result"]["isError"])
        self.assertTrue(responses[5]["result"]["isError"])
        self.assertEqual(responses[6]["result"]["structuredContent"]["status"], "missing")

    def test_codex_offline_and_missing_detail(self):
        codex = packs.read(ROOT / "examples" / "codex-extensions.pack.json")
        question = "Where should teammates install a plugin bundling our skill and MCP connector?"
        with patch("socket.socket.connect", side_effect=AssertionError("network unavailable")):
            answer = packs.ask(codex, question)
            partial = packs.ask(codex, question + " What is our tenant's seat limit?")
            missing = packs.ask(codex, "What is our tenant's seat limit?")
            self.assertEqual(answer["status"], "answered")
            self.assertEqual(answer["surfaces"], ["ChatGPT desktop app", "Codex CLI"])
            self.assertEqual(partial["status"], "partial")
            self.assertEqual(partial["citations"], answer["citations"])
            self.assertEqual(partial["unresolved"], ["What is our tenant's seat limit"])
            self.assertEqual(missing["status"], "missing")
            self.assertFalse(missing["citations"])
            for citation in answer["citations"]:
                self.assertEqual(packs.reopen(codex, citation["id"]), citation)

    def test_surface_followup_inherits_only_reviewed_installation_guidance(self):
        codex = packs.read(ROOT / "examples" / "codex-extensions.pack.json")
        main = "Can my teammates install a reusable skill and its MCP connector as one package"
        baseline = packs.ask(codex, main + "?")
        for suffix in (", and where?", "? Where can they install it?"):
            with self.subTest(suffix=suffix):
                result = packs.ask(codex, main + suffix)
                self.assertEqual(result["status"], "answered")
                self.assertEqual(result["surfaces"], ["ChatGPT desktop app", "Codex CLI"])
                self.assertEqual(result["citations"], baseline["citations"])
                self.assertFalse(result["unresolved"])
        for suffix in (
            ", and where can they install it on our tenant?",
            "? What is our tenant's seat cap, and where?",
        ):
            with self.subTest(suffix=suffix):
                result = packs.ask(codex, main + suffix)
                self.assertEqual(result["status"], "partial")
                self.assertTrue(result["unresolved"])
        self.assertEqual(packs.ask(codex, "Where can they install it?")["status"], "missing")
        self.assertEqual(
            packs.ask(codex, "How do I create a hook? Where can they install it?")["status"],
            "partial",
        )

    def test_automatic_skill_activation_can_be_disabled_per_skill(self):
        codex = packs.read(ROOT / "examples" / "codex-extensions.pack.json")
        for question in (
            "How do I turn off automatic skill activation but still invoke the skill from the Codex CLI?",
            "Can I make a skill manual-only in Codex and still call it by name?",
        ):
            with self.subTest(question=question):
                answer = packs.ask(codex, question)
                self.assertEqual(answer["status"], "answered")
                self.assertIn("policy.allow_implicit_invocation to false", answer["summary"])
                self.assertIn("agents/openai.yaml", answer["summary"])
                self.assertIn("Codex CLI", answer["surfaces"])
                self.assertEqual(
                    [c["record"] for c in answer["citations"]],
                    ["skill-metadata", "skill-policy-value", "skill-policy-file", "skill-invoke"],
                )
        self.assertEqual(
            packs.ask(codex, "Can I disable automatic activation for all skills across my tenant?")["status"],
            "missing",
        )

    def test_generic_brief_extracts_actual_section_without_authored_claim(self):
        source = self.brief["sources"][0].copy()
        del source["passages"]
        self.brief["sources"] = [source]
        self.brief["claims"] = []
        self.brief["domain"] = "Codex skill distribution with plugins"
        self.documents[source["url"]] = (
            "# Build skills\n\n## Distribute skills with plugins\n\n"
            "A reusable Codex skill can travel with a plugin in this fixture.\n"
        )
        pack, _ = self.build()
        result = packs.ask(pack, "What does Distribute skills with plugins say?")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["claims"], [])
        self.assertIn("in this fixture", result["citations"][0]["passage"])
        uncertain = packs.ask(pack, "What does a Codex skill cost to distribute?")
        self.assertEqual(uncertain["status"], "missing")
        self.assertFalse(uncertain["citations"])

    def test_paper_to_repository_offline_and_matching_pin(self):
        pack = packs.read(ROOT / "examples" / "ragas.pack.json")
        answer = packs.ask(pack, "Which repository implements the reference-free Ragas evaluation paper?")
        self.assertEqual(answer["status"], "answered")
        self.assertEqual({c["provider"] for c in answer["citations"]}, {"github", "arxiv"})
        self.assertEqual({c["revision"] for c in answer["citations"]},
                         {"2309.15217v2", "8c63f10d500c44efbf24fdb9e2920de2104c321c"})
        for citation in answer["citations"]:
            self.assertEqual(packs.reopen(pack, citation["id"]), citation)
        with self.assertRaises(ValueError):
            packs.urls({"provider": "arxiv", "paper": "2309.15217"})
        with self.assertRaises(ValueError):
            packs.urls({"provider": "github", "repo": "openai/skills", "commit": "main", "path": "README.md"})

    def test_repository_usage_resolves_the_pinned_command(self):
        pack = packs.read(ROOT / "examples" / "ragas.pack.json")
        for question in (
            "How do I clone the Ragas example project?",
            "Which command starts the RAG evaluation project in the Ragas README?",
        ):
            with self.subTest(question=question):
                answer = packs.ask(pack, question)
                self.assertEqual(answer["status"], "answered")
                self.assertIn("ragas quickstart rag_eval -o ./my-project", answer["summary"])
                self.assertEqual([c["record"] for c in answer["citations"]], ["repo-rag-template"])
                citation = answer["citations"][0]
                self.assertEqual(packs.reopen(pack, citation["id"]), citation)
        paper = packs.ask(pack, "What is the goal of reference-free Ragas evaluation?")
        self.assertEqual([c["record"] for c in paper["citations"]], ["paper-approach"])
        missing = packs.ask(pack, "Which command installs the Ragas Python package for evaluation?")
        self.assertEqual(missing["status"], "missing")
        self.assertEqual(missing["citations"], [])

    def test_google_requires_declared_free_configuration_and_returns_only_leads(self):
        response = {"items": [{"link": "https://learn.chatgpt.com/docs/hooks", "snippet": "Search snippet"}]}
        with patch.dict(os.environ, {}, clear=True), patch.object(packs, "fetch") as fetch:
            self.assertEqual(packs.google_discover("hooks", get=fetch)["status"], "unavailable")
            fetch.assert_not_called()
        free = dict(GOOGLE_SEARCH_API_KEY="fixture", GOOGLE_SEARCH_ENGINE_ID="fixture",
                    WIKI_SOURCE_GOOGLE_FREE_QUOTA="1")
        with patch.dict(os.environ, free, clear=True):
            self.assertEqual(
                packs.google_discover("hooks", get=lambda url: json.dumps(response)),
                {"status": "searched", "leads": ["https://learn.chatgpt.com/docs/hooks"]},
            )


if __name__ == "__main__":
    unittest.main()
