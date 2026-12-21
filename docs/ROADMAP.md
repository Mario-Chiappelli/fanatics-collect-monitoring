# Engineering roadmap

IDs refer to the [baseline audit](DEVELOPMENT_STATUS.md). These are deferred
items, not authorization to run paid checks or change repository settings.

## Before expanding production use

1. **H3 · Preview trust.** Retire the temporary opt-in push path after confirming
   manual preview parity. Gate secrets behind a reviewed revision boundary.
   Prove an untrusted branch cannot obtain account keys or write private state.
2. **H2 · State durability.** Before enforcing branch rules, select a protected
   state destination or dedicated writer via ADR. Exercise overlapping scheduled
   and manual runs, push rejection, restart and reconciliation with synthetic
   accounts. Demonstrate preserved attempts, alert history and no general bypass.
3. **H1 · Auction evidence.** With separate authorization, compare official
   documentation, sanitized paired search/detail observations and visible
   auction quotes for no-bid, active and extended lots. Verify premium, minimum
   increment and invoice rounding. Keep API price filtering unverified until proven.

## Next maintenance work

- **M1** Quantify missed repricing on synthetic pages. Consider a bounded
  reconciliation pass only if justified by coverage and quota.
- **M2** Record dated provider references, approved fixture provenance, permitted
  retention and deletion rules for public and private history. Verify usage
  reconciliation with representative sanitized headers and payloads.
- **M3** Inventory YAML coercions before tightening validation. Add compatibility
  cases and safe, field-level diagnostics for bad environment values.
- **M4** Exercise crash-after-acceptance recovery. Evaluate an idempotent delivery
  provider or durable outbox if duplicates justify it. Verify multipart display
  in authorized inboxes separately from automated tests.
- **M5** Align per-run outcomes and exclusion diagnostics across jobs. Move
  provider-specific normalization behind an adapter when touching those seams.
- **L1** Expand CLI failure, service wiring and cross-platform lock tests.
  Review coverage trends and missed risk before introducing a threshold.
- **L2** Evaluate hash-locked installs and Python dependency update automation.
  Remove the actionlint exception when the parser accepts queue syntax.

Revisit database storage when Git growth or serialization delays become
measurable. Keep additional strategies, sold-item research and shared snapshot
work separate from this baseline. No automated trading is planned.
