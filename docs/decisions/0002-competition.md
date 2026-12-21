# 0002 Shared active supply observations

2026-12-21 · Accepted for local implementation

Both jobs can encounter the same card with different acquisition IDs, costs
and resale objectives. Caching rendered advice would leak those assumptions
between reports. Per-run counters would reset on manual dispatch.

Reuse the private state adapter for scoped observation documents and separate
job/day reservations. Key observations by canonical identity and search scope.
Store complete snapshots including empty results, timestamps and listing
references. Recompute exclusions, ranks and financial limits at consumption.
Conditional writes on GitHub and local locks prevent lost reservations.
Count before sending, accepting a lost slot on interruption. Keep the existing
serialized workflow and monthly request ledger. Dry runs account for usage
but leave observations untouched. Local files and hosted state are separate.

This avoids a new database and public listing history. Private writes add
latency and commits. TTL controls reuse only. Old documents and Git history
persist. Review retention and contention before increasing volume or adding
inventory. Never infer days of supply from a truncated sales window or mixed
marketplaces. Revisit when complete Fanatics velocity is available.
Verify with tests/test_competition.py and the [shared gate](0001-quality.md).
