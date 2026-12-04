# Command guide

In Codex use `$wiki-source <request>`. The helper runs on Python 3.10+ with the standard library. In examples, W stands for `python3 /path/to/wiki-source/scripts/wiki_source.py`. Arguments ending in JSON accept a path or `-` for JSON via stdin. Store jobs and cached pages locally in ~/.local/share/wiki-source/jobs.sqlite; override with WIKI_SOURCE_STORE or global --store. Never put tokens in the job spec.

| User action | Helper invocation |
|---|---|
| Find candidates | W discover "Barcelona football club" --language en |
| Resolve an article | W identify "FC Barcelona" --language en |
| See scope without changes | W preview request.json |
| Ingest | W start request.json, read pages, record each topic, then W finish JOB |
| Find a passage | W read JOB "FC Barcelona" --find "Current squad" --offset 0 --count 20 |
| Save a topic | W record JOB players players.json |
| Inspect progress | W status [JOB] or W resume JOB |
| List or decide exceptions | W review JOB; W review JOB --index 2 --decision accept |
| Export | W export JOB my-bundle.json |
| Reverse publication | W undo JOB |

## Request example

```json
{"subject":{"id":"Q7156","label":"FC Barcelona"},"language":"en","topics":["players","rivals","stadium","landmarks","great_moments","worst_moments","heroes"],"limits":{"rivals":5,"landmarks":5,"great_moments":5,"worst_moments":5,"heroes":5},"destination":{"competition":"PD","season":2026,"club_name":"FC Barcelona","include_squad":true}}
```

The year is an example start year. Use the requested season. A football destination calls the configured loopback resolver; its response supplies the stable club ID and provider coverage. In standalone mode omit destination. Use export_only=true to explicitly export inside an integrated checkout. For “ten more” consult the earlier bundle, retain the original subject, and exclude previously supplied entity/value pairs.

A topic proposal contains entities, claims, and gaps. Example format (replace index, passage, and value with the actual pinned read):

```json
{"entities":[{"id":"Q1492","label":"Barcelona"}],"claims":[{"subject":"Q48435","predicate":"located_in","value":"Barcelona","object":"Q1492","title":"Sagrada Família","block":11,"passage":"Location | Barcelona, Spain","status":"accepted","valid_at":null}],"gaps":[]}
```

Within a collecting job a corrected proposal replaces that topic. After finish start a new job to refresh. Bundle exports are immutable source proposals; the local receipt records review decisions and undo. For standalone use, distribute the receipt alongside the export when decisions matter. Published files already copied to another machine cannot be recalled by undo. If the adapter response was interrupted, retry finish on the same job ID. If a provider rate limit lasts more than 30 seconds, leave the job resumable.

## Integration

The nearest .wiki-source.json up to the Git root declares schema_version, skill_release, project and the loopback api URL. Start the local Football-AI pack from a release supporting this contract. resolve-club confirms a single membership. finish sends the bundle to POST /api/projects/{project}/wiki-bundles. review and undo send decisions to the same project under the job ID. Preserve the local job store when upgrading or moving machines.

Compare two finished jobs for the same scope with `W diff NEW_JOB PREVIOUS_JOB`. A value absent from a later observation is a candidate for investigation; a source outage cannot withdraw a record. `export` also writes an adjacent .receipt.json with per-topic counts, decisions and outstanding gaps.

### Optional MCP discovery

The skill ships ProfessionalWiki’s MediaWiki MCP 0.24.0 integration with a lockfile, a stdio launcher, and an anonymous read-only English Wikipedia configuration. From the skill checkout run:

```sh
npm ci --prefix mcp
codex mcp add wiki-source-mediawiki -- "$PWD/mcp/start.sh"
```

Open a fresh session for search-page, get-page-history and get-revision. Use the pinned reader to record the selected passage. Remove the registration with `codex mcp remove wiki-source-mediawiki`.

### Troubleshooting

If the server connection fails, check the configured loopback port and run status/resume in the original job store. Re-run finish once the Football-AI service is up. If a local team name maps to several pages, resolve its provider ID and exact Wikipedia identity; repeat start with explicit subject confirmation only after the user resolves the ambiguity. For an archived season, label the provider roster with its season and current Wikipedia evidence with its observation date. For an empty topic, write a gap and continue independent topics. An unavailable API key affects provider lookups; Wikipedia requires no key.

The npm distribution of the MediaWiki server and its upstream MIT license are included under `mcp/vendor/`. The lockfile pins its transitive dependencies.

## Independently inspected primary material

Install the locked MCP dependencies with `npm ci --prefix mcp` in the skill checkout. Discovery identifies the page. On a cache miss, `read` acquires its numbered revision through the bundled read-only MediaWiki MCP. A failed or incomplete read can be retried.

After opening a club archive, interview or supporters’ publication, save its visible text locally. Run `W read-primary JOB metadata.json article.txt`. Supply publisher, title, HTTPS url, ISO UTC retrieval time in `checked`, and publication date in `published` (YYYY-MM-DD or null). Record a claim with the returned `primary` ID and an exact short `passage` from that capture in place of title and block. Multiple captures of a changing page are independent. Attribute personal recollections in the claim value.

A mixed export uses schema 2. Each source has type `wikipedia` or `primary`. The latter includes the SHA-256 of the UTF-8 saved excerpt. Locally assigned `history:` IDs can identify a fixture or tradition lacking an article. Existing schema 1 jobs still export their original bundles. A Wikipedia-only job with ordinary Wikipedia entity IDs still writes schema 1.
