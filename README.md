# wiki-source 0.5.0

A Codex skill that turns natural-language research requests into portable, revision-pinned evidence. Python 3.10+; Football-AI is optional. Use the local MediaWiki API reader directly or an available ProfessionalWiki MediaWiki MCP connection for discovery. Install the pinned Node dependencies with `npm ci --prefix mcp` for revision reads through the bundled anonymous MediaWiki MCP. Schema 2 adds primary-source excerpts alongside Wikipedia. Online acquisition needs internet access; cached reads, export and status work offline.

## Install, update, rollback

From this independent repository run `python3 install.py`. Start a new Codex session and invoke `$wiki-source`. Installation links the skill to this checkout in the user's Codex skills directory. Use the pinned skill revision for reproducibility. To update, inspect release notes, check the consuming application's schema/skill pins, then check out the chosen release. Roll back by checking out the previous compatible tag. Remove only this link with `python3 install.py --uninstall`; the job database and exported files are retained. No network publishing or global MCP configuration is required.

## Try it

The research engine generates questions and revision-bound answers from club, player, competition and film articles. It can run as a standalone Python script or as the installed `wiki-research` command. [Commands, profiles and evidence exams](references/research.md)

- `$wiki-source the architects, construction start and location of the Sagrada Família`
- `$wiki-source preview FC Barcelona men's first team, current players, stadium and rivals`
- `$wiki-source Barcelona current players, rivals, stadium, city monuments, greatest and worst moments, all-time heroes`
- `$wiki-source resume JOB_ID`, `$wiki-source review JOB_ID`, `$wiki-source export JOB_ID`, `$wiki-source undo JOB_ID`

[Command cookbook and integration](references/commands.md) · [Evidence format and sourcing rules](references/evidence.md) · [Codex skill](SKILL.md) · [ProfessionalWiki MCP](https://github.com/ProfessionalWiki/MediaWiki-MCP-Server)

Run `python3 -m unittest discover -s tests`. Run `python3 examples/landmark.py --output landmark.json` from any checkout for a live standalone demonstration. The football adapter can be tested separately with examples/contract-v1.json. Release 0.1.0 introduces bundle schema 1. Incompatible major versions require a new consumer or an explicit migration.

The bundled read-only MediaWiki MCP launcher and locked server dependency live in `mcp/`. Follow the command guide to register it for source acquisition. The separate [offline pack MCP server](references/packs.md#offline-mcp-consumer) answers questions and opens saved citations without Node dependencies.

For a new KG_RAG project or an existing pack with a coverage gap, use `$wiki-source` with [the planning workflow](references/planning.md).

## Source packs

Run these commands from this checkout, or replace `python scripts/research.py` with the installed `wiki-research` command.

```powershell
python scripts/research.py scout examples/codex-topic.brief.json --output .wiki-source/codex-topic.pack.json
python scripts/research.py scout examples/codex-extensions.brief.json --output .wiki-source/codex.pack.json
python scripts/research.py ask-pack .wiki-source/codex.pack.json --question "Where should my team install a plugin that bundles a reusable skill and an MCP connector?"
python scripts/research.py refresh examples/codex-extensions.brief.json --changed-only --output .wiki-source/codex.pack.json
python scripts/research.py open-citation CITATION_ID --revision PACK_REVISION
```

A topic brief names the domain and official seed documents. Scout extracts bounded passages and can quote a named section offline. For questions requiring synthesis, add reviewed claims with qualifying terms and cite the exact excerpts supporting each claim. Scout admits an excerpt only when it occurs in the selected section of the fetched source. A question with both supported and unresolved parts returns the supported answer and identifies the unresolved part. See the [brief and command reference](references/packs.md).

The shipped [Codex extensions pack](examples/codex-extensions.pack.json) covers skills, hooks, plugins, connectors and MCP. The [Ragas expedition](examples/ragas.brief.json) follows the reference-free evaluation paper to its repository and pins the implementation evidence to a commit. Both packs are in NLKE format and can be installed with `nlke install PACK`. Use `ask-pack` for the expedition's reviewed multi-source answers and `open-citation` to read their saved passages.
