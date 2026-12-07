# Source packs

Start from a JSON brief with format `1`, a lowercase `id`, a `title`, a short `domain` statement and a list of `sources`. Give each source a provider and title.

| Provider | Source fields | Revision |
| --- | --- | --- |
| `openai` | Official `url` ending in `.md` from learn.chatgpt.com or developers.openai.com | SHA-256 of the fetched text |
| `github` | `repo` as owner/name, full `commit` SHA, and file `path` | Supplied commit and fetched text hash |
| `arxiv` | `paper` as a versioned arXiv ID such as `2309.15217v2` | Paper version verified in the HTML and fetched text hash. Requires a version with HTML. |

For a paper-to-repository expedition, list the paper first and add `from_paper` to the GitHub source. This names the paper revision whose selected passage contains the repository link. Use `paper_repo` when a verified repository rename differs from the paper's link. The [Ragas brief](../examples/ragas.brief.json) and [pack](../examples/ragas.pack.json) show both identifiers.

A source without `passages` gets up to five relevant excerpts ranked using terms from the brief. Ask `What does SECTION say?` to quote a named section, or inspect related evidence when the pack cannot establish an answer. For a reviewed pack, give passages an `id`, `name`, `section`, `text`, and an optional `anchor` for the publisher's section. Review each written answer against its listed `evidence` passage IDs. The `match` groups require at least one phrase from every group. An optional `exclude` list can narrow a route, and `surfaces` records explicitly supported product surfaces. Questions outside the review coverage may need a more specific phrasing or new evidence. See the [reviewed Codex brief](../examples/codex-extensions.brief.json).

`scout` acquires the sources and creates a portable pack. It caches full public documents in the local store and exports the selected excerpts with section, source URL, check time and source revision. Use `--google` only when an existing Google Custom Search project already has zero-spend quota, with `GOOGLE_SEARCH_API_KEY`, `GOOGLE_SEARCH_ENGINE_ID`, and `WIKI_SOURCE_GOOGLE_FREE_QUOTA=1` set in the environment. It adds discovery URLs to the receipt. Review the leads, add approved underlying source URLs to the brief, and fetch those sources before admitting evidence.

`refresh BRIEF --changed-only --output PACK` checks source fingerprints and reuses unchanged evidence. An excerpt removed upstream appears in `gaps` and its dependent claims leave the current pack. If a fetch fails or every excerpt is missing, the active output file is preserved. A refresh archives the previous pack even when it was copied into a new store. Re-importing identical evidence keeps the same pack revision.

`ask-pack PACK --question QUESTION` and `open-citation CITATION_ID --pack PACK` use the portable snapshot offline. After a refresh, reopen a previous revision with `open-citation CITATION_ID --revision PACK_REVISION --store STORE`. The saved passage and hash identify what was read at the time. The canonical URL opens the publisher's page, which may have changed for unpinned documentation.

Use `ask-pack PACK --question QUESTION --trace` to see the evidence available to the pack, the reviewed claims eligible for each part of the question, the ranking decisions and the final citation set. For additive coverage, start with a brief containing the existing and proposed material and run `enrich BRIEF --baseline PACK --output CANDIDATE`. It checks previous excerpts, aliases, claims and pack examples before writing a distinct candidate. Repeat `--retain-question QUESTION` to require the same baseline answer and evidence for each named question. Replay the rest of your acceptance cases on the candidate before updating the consumer. [Planning and handoff](planning.md)

## Offline MCP consumer

Run from this checkout with `python scripts/pack_mcp.py`, or `wiki-pack-mcp` after Python package installation. Use the server in the project or profile that needs the pack. A fixed pack is convenient for shipping a verified pack with a skill.

```powershell
codex mcp add wiki-pack -- python D:/path/to/wiki-source/scripts/pack_mcp.py --pack D:/path/to/project.pack.json
```

`ask-pack` takes `question` and optional `trace`. `open-citation` takes `citation_id`. In fixed-pack mode, both accept optional `revision` to verify the file still matches the expected snapshot. A fixed-pack server accepts no caller-supplied paths. For general use, omit the server's `--pack` and pass `pack_path` to each tool. For an archived revision, pass `revision` with the local `store_path` containing `revisions/`. When a call supplies `pack_path` with `revision`, the server checks that exact digest before answering. Both tools use local files and return the same answer and saved passage data as the CLI. Use `codex mcp remove wiki-pack` in the same profile to remove registration.
