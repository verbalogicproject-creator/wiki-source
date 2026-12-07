# wiki-source owner guide

wiki-source turns research requests into portable evidence with reproducible citations. Football-AI consumes revision-pinned football evidence. The standalone pack tools also support topics outside football.

## Run and verify

Use Python 3.10 or newer. Run `python -m unittest discover -s tests -q` from this checkout. Expect all tests to pass offline. Follow the [commands](references/commands.md) to fetch or resume a source job and the [pack guide](references/packs.md) to export evidence. Reopen an exported citation using the original record ID and revision. Compare those IDs before asking a downstream project to adopt a refresh.

## Cold-start Codex

Read [README.md](README.md), [SKILL.md](SKILL.md) and [evidence formats](references/evidence.md). This checkout owns the implementation. Inspect `scripts/wiki_source.py` for acquisition and `scripts/packs.py` for portable packs. Use the offline suite above before changing a schema or reader. The next integration check is to compare the consumer's `.wiki-source.json` pin against the intended wiki-source revision and replay a known cited football answer before updating the pin.
