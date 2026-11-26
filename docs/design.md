# Proposal for Picnic — editable weekly basket

**Decision requested.** Evaluate one draft-basket workflow in a single market.
Start with households planning three meals and reviewing substitutions before
applying the draft. Compare the assisted journey with the existing shopping flow.

**Architecture.** Keep meal intent and shopper revisions in versioned state.
Resolve recipe needs to actual product IDs against authoritative assortment,
inventory and pricing services. Validate quantities, exclusions, prices and
availability in deterministic code. Return a line-level diff on changes and
require fresh approval when material facts change. Keep fulfilment and basket
write authority with existing services.

**Evidence to collect.** Use offline replay to measure mission completion,
correctness, clarification quality, latency and cost per correct completion.
Move to shadow traffic before a user-reviewed pilot. For the pilot, measure
accepted drafts, subsequent line corrections, abandonment, customer effort
and serving cost. Agree on minimum improvements and stop criteria before
enrolment. Pause for a confirmed hard-rule violation or unauthorized write.

**Prototype scope.** Weekbasket implements the draft contract and tests it with
synthetic inputs. An internal pilot is required to establish customer and
fulfilment impact.

## Architectural decisions

| Decision | Alternative | Trade-off |
|---|---|---|
| Typed patches and authoritative draft construction | Let a model emit independent cart writes | Structured changes are auditable and replayable. They constrain the supported language and operations. |
| Stock-bounded pack selection in cents | Take the top-ranked SKU for every need | The solver can combine packs and check hard constraints. Stock and prices are static within a demo snapshot. |
| Exact aliases and controlled synonym expansion | Start with a dense index | Easy to measure and debug at this catalog size. Limited coverage outside the dictionary makes dense retrieval a useful future ablation. |
| Small trained intent classifier for the main benchmark | Require a large external or local LLM | CPU-only replay is repeatable. The classifier only handles narrow serving corrections. Extend model scope once suitable evidence and data exist. |
| SQLite transactions and draft versions | Distributed saga | Atomic in the single-process demo. A real cross-service basket update would require an authoritative version and inventory semantics from the service owners. |

## Failure modes and release criteria

| Failure | Behavior |
|---|---|
| Unknown allergen label with an explicit exclusion | Block the item from candidate selection. |
| Changed price or stock after review | Reject the stale revision and display the new diff before fresh approval. |
| Duplicate confirmation | Replay the saved result for the same session, version, and key. |
| Competing edit | Reject writes based on an older version. |
| Unclear instruction or timeout | Preserve the existing draft and request a supported, explicit command. |
| No eligible pack or insufficient budget | Return an unresolved reason and block confirmation. |

Pull requests and pushes run the unit, concurrency, and HTTP smoke suite and
compare eligible completions to the scenario contract. The benchmark publishes
timing without a shared-runner timing gate. For a real pilot, use a fixed load
profile on target infrastructure to set release thresholds.
