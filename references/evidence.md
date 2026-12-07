# Bundle evidence rules

schema_version is the format major. extractor_version is the producing skill release. Each job has one stable UUID, subject, optional destination, topics, entities, claims and gaps. IDs are Wikidata QIDs when known, otherwise stable namespaced IDs such as wp:en:123. Keep the original article title even after a redirect. Claims contain subject, predicate, value, optional object, topic, publication status, valid_at and source. Source includes pageid, language, revision, section, passage, permanent URL, observation timestamp and attribution. Preserve the checked timestamp separately from the period of validity. A changed article hash alone does not prove a player left a club.

Use source wording for the factual core. Resolve the exact entity before publishing. Attribute rankings to the named author or publication. Conflicting facts, temporary venues and permanent venues require context; record uncertainty when the source cannot supply it. Referencing Wikipedia in two languages does not constitute independent verification. Preserve linked official sources as discovery leads unless their contents were independently retrieved. Quotes and translations retain original attribution. Compact exports should contain only the cited passages needed to verify the claims.

For a city landmark use club → based_in → city and monument → located_in → city, each with its own source. Publish a direct club-to-monument link only where a source documents that relationship. For squads include membership role, as-of information and explicit coverage. Use “selected examples” for open-ended moments and heroes. Distinguish unavailable sources, ambiguity, conflicting accounts and no evidence found. For a refresh summarize additions, unchanged values, candidates for withdrawal and unresolved values; a failed fetch leaves the last successful evidence available.

## Plain-text relationship targets

First establish the relationship from the sentence and its subject. Then identify each target in the destination scope. An unlinked name can support an edge. Obtain aliases from independently established identities. A link to an event or a shared name alone cannot settle an endpoint.

For a recording proposal, each declared entity can carry verified aliases. The export preserves these for later search. For each target in the sentence, submit one claim with `target_label` copied from the pinned passage. A unique label or alias binds the exported object ID. Multiple or missing matches produce an individual review claim and named gap. An independently verified explicit object ID can disambiguate eligible candidates. All claims retain the same original passage when a sentence enumerates several targets.

New source records carry `origin_group`. Wikipedia uses the language and page ID across revisions. Primary captures use the inspected URL without its fragment. Multiple excerpts from that origin represent one known source. Searchable titles, section paths, dates and aliases supplement the verbatim excerpt. Use the pinned passage for verification.

For example, given a destination entity named “FC Internazionale Milano” with verified alias “Inter”, record the rivalry stated by Milan’s article using target_label “Inter”. Inspect the published rival ID, revision and passage. On an isolated import, reverse publication and verify the original citation is still readable.

For schema 2 primary captures, retain the publisher, title, URL, checked time, publication date when known, and a brief verbatim excerpt. Verify its UTF-8 SHA-256 on import. Preserve perspectives separately from match facts. A mention of a player in a fixture article needs explicit evidence of participation before recording a played_in relationship.
