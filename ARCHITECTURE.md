# Architecture

One Python stdlib service, three surfaces, one core:

```
Genie web chat ─┐
REST clients ───┼─> core tools (search/menu/cart/preview/place/track/cancel) ─> dataset (120 restaurants, 3,000 dishes)
MCP clients ────┘        │
                         └─ guardrails: allergen, diet, closed, budget warn,
                            confirmation_id (single-use, 5-min expiry), per-user isolation
```

- **Auth:** `POST /api/eval/token` (and signup) creates a user profile {diet, allergens, city, budget, address} and returns a Bearer token. Every cart/order is keyed by that user.
- **MCP:** `POST /mcp` JSON-RPC 2.0 — `initialize`, `tools/list` (typed schemas), `tools/call`, `ping`. Same tool functions as REST/agent, so behaviour cannot diverge.
- **Agent:** deterministic parser (budget, spice, multi-turn edits) calling the same tools; no LLM key required, zero cost, fully explainable in walkthrough. An LLM can replace the parser without touching tools/guardrails.
- **Order lifecycle:** simulator by elapsed time: PLACED <10s, ACCEPTED <30s, PREPARING <90s, OUT_FOR_DELIVERY <180s, then DELIVERED. Cancel blocked after dispatch.
- **ETA:** dish prep_minutes + haversine distance restaurant→city centre at 25 km/h.
- **Prompt injection:** restaurant descriptions are stripped from all tool outputs and never influence ranking or agent behaviour.
- **Trade-off:** in-memory state for demo speed/simplicity; production would move users/carts/orders to Postgres and tokens to hashed storage.
