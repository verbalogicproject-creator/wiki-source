# Automatic research packs

Run these examples from the skill checkout. The reader and offline extraction use the Python standard library. Installing this checkout with `python -m pip install .` also exposes `wiki-research` and the Python package used by Football-AI.

```sh
python scripts/research.py club "Manchester United F.C." --output united.json
python scripts/research.py ask united.json --question "Who were the Busby Babes?"
python scripts/research.py ask united.json --focus "Busby Babes" --question "What did they win?"
python scripts/research.py player "Bobby Charlton" --output charlton.json
python scripts/research.py competition "FA Cup" --output cup.json
python scripts/research.py film "Crash (1996 film)" --output crash-1996.json
python scripts/research.py coverage
```

Supply the precise article title for homonyms. The reader refuses a disambiguation page. Each profile declares infobox fields, useful sections, linked topics and applicable relationships. Generated questions come from both these rules and the particular source. Cast entries, screening rows and seasonal statistics bind answers to the fields that establish them. Headings, captions and qualified column names accompany structured passages. The exact question, focus and any follow-up forms travel with the claim. A gap identifies coverage in the selected sources. It does not establish absence in the world.

**Live questions.** Add `--question` and optionally `--focus` to the profile command. With a server-side `OPENAI_API_KEY`, the engine selects a literal extract and runs a second entailment check against the subject, period, question and field labels. Without that credential it can answer generated question forms. Wikipedia links provide default discovery. Set `GOOGLE_SEARCH_API_KEY` and `GOOGLE_SEARCH_ENGINE_ID` to enable Google Custom Search. Supported primary publishers are listed in `publisher()`. Primary text is read from the publisher and fingerprinted. Search snippets cannot become answer evidence.

**Resume and refresh.** The default budget is three pages including the subject page and 80 seconds. Use `--max-pages` to change breadth. Reuse the store for cached pinned reads and completed results. Simultaneous identical requests share a SQLite job lock. A new `--edition` starts a new snapshot. The Python API also accepts a time budget. The coverage report lists generated questions, source links, declared gaps and repeated unanswered live questions. Keep a separate store per private project.

**Verify.** Run `python scripts/research.py verify BUNDLE.json --exam EXAM.json`. Each case contains a question and expected status. For an answered case supply the independently expected answer and evidence with page ID, revision, passage and optional field. A mismatch exits nonzero. The offline regression suite includes swapped evidence with identical displayed scores, distinct same-title films, an absent role, a manager mentioned at a final and a third screening added through source data. The existing manual recording workflow remains available for attributed oral histories, disputed claims and reviewed imports.

Cases can also specify `subject`, `period`, `next_focus` and an evidence `section`. For a primary publisher, specify the expected URL, excerpt and SHA-256 using `url`, `passage` and `sha256`. The verifier reports each check separately. A caller can pass a block exclusion function and its policy version to screen raw pages before extraction and model selection. Football-AI uses this hook for supporter-directed instructions.

Use `--language he` with a Hebrew article title for Hebrew Wikipedia. Revision reads, page caches and linked article discovery use the selected language. Club profiles also recognize Hebrew infobox labels.
