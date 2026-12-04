# wiki-source 0.3.0

A Codex skill that turns natural-language research requests into portable, revision-pinned evidence. Python 3.10+; Football-AI is optional. Use the local MediaWiki API reader directly or an available ProfessionalWiki MediaWiki MCP connection for discovery. Install the pinned Node dependencies with `npm ci --prefix mcp` for revision reads through the bundled anonymous MediaWiki MCP. Schema 2 adds primary-source excerpts alongside Wikipedia. Online acquisition needs internet access; cached reads, export and status work offline.

## Install, update, rollback

From this independent repository run `python3 install.py`. Start a new Codex session and invoke `$wiki-source`. Installation links the skill to this checkout in the user's Codex skills directory. Use the pinned skill revision for reproducibility. To update, inspect release notes, check the consuming application's schema/skill pins, then check out the chosen release. Roll back by checking out the previous compatible tag. Remove only this link with `python3 install.py --uninstall`; the job database and exported files are retained. No network publishing or global MCP configuration is required.

## Try it

- `$wiki-source the architects, construction start and location of the Sagrada Família`
- `$wiki-source preview FC Barcelona men's first team, current players, stadium and rivals`
- `$wiki-source Barcelona current players, rivals, stadium, city monuments, greatest and worst moments, all-time heroes`
- `$wiki-source resume JOB_ID`, `$wiki-source review JOB_ID`, `$wiki-source export JOB_ID`, `$wiki-source undo JOB_ID`

[Command cookbook and integration](references/commands.md) · [Evidence format and sourcing rules](references/evidence.md) · [Codex skill](SKILL.md) · [ProfessionalWiki MCP](https://github.com/ProfessionalWiki/MediaWiki-MCP-Server)

Run `python3 -m unittest discover -s tests`. Run `python3 examples/landmark.py --output landmark.json` from any checkout for a live standalone demonstration. The football adapter can be tested separately with examples/contract-v1.json. Release 0.1.0 introduces bundle schema 1. Incompatible major versions require a new consumer or an explicit migration.

The bundled read-only MediaWiki MCP launcher and locked server dependency live in `mcp/`. Follow the command guide to register it.
