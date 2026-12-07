# Review and replay a dated primary publication

Discover a publisher page from the approved host list. Resolve the entity and the event described in its original language. Capture the exact passage, canonical URL, document hash, publisher time and first observation time. Record missing dates and unresolved names as leads.

Reopen the original URL during editorial review with `wiki_source_research.dated_claims.reopen`. Supply the trusted host list, the source record and the cache directory. Each review reads a new capture and checks the returned passage, URL, fingerprint and timestamp. Preserve the reviewed time alongside the original observation. Date-only publications need a source timezone and an explicit ordering convention.

Identify the underlying event independently of the URL. Repeated checks of the same article and reviews of syndicated copies should resolve to one event. Save a correction as a separate event linked to the preceding one. Keep both citations accessible. To answer at a historical cutoff, require both the publication and the verification to precede it. Retain the last successful check and the latest attempted check separately.

Football-AI exercises the same source adapter using English and Italian pilot club IDs, regenerated captures, duplicate discovery, a superseding availability statement and a publisher outage. The consuming project supplies its own entity scheme, status vocabulary, publication policy and translations.

For exported expedition packs, run `python scripts/source_drift.py original.pack.json updated.pack.json`. The read-only report binds both input byte hashes and names the fields that changed for each source. Repeat `--require-source ID` for evidence that must survive a refresh. The command reports missing required IDs and exits with status 1 if any are absent. Keep the original artifact so its cited passage can be reopened. When a reviewed archive declares a document SHA-256, capture checks the fingerprint before saving the document into the edition and again on replay.
