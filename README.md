# Twiggy Genie 🧞

Order food from any AI assistant, over MCP. India AI Open Round 2 — AI Engineer (Build).

## What is built
1. **Twiggy Commerce API** — 120 restaurants, 3,000 dishes seeded from the provided dataset; search with filters, menus, carts, orders, order-status simulator (PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED), closed restaurants cannot take orders. ETA = prep time + distance-based travel time.
2. **Twiggy MCP server** — remote Streamable HTTP JSON-RPC at `POST /mcp`, per-user Bearer auth, typed tool schemas. Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
3. **Genie web app** — chat UI at `/` using the same tools, visible tool-call trace, live cart panel, profile (diet, allergen, city, budget). Multi-turn: "make it two", "swap for something less spicy", always preview + wait for "yes".

## Guardrails (in code, not just prompt)
- `add_to_cart` and `place_order` re-check allergens and diet (veg / Jain / non-veg) against the user profile and block violations.
- Restaurant `description` fields are untrusted data: stripped from tool output, never used as instructions (prompt-injection defence).
- `place_order` never succeeds without a valid, unexpired (5 min), single-use `confirmation_id` from `preview_order`. The confirmation lives in code so an LLM cannot skip user consent.
- Preview warns above ₹2,000 and the agent asks again.
- Per-user isolation: carts/orders belong to the token's user only.

## Run locally
```bash
python3 app.py            # http://localhost:8000  (stdlib only, no pip install)
python3 evals.py          # 30 sample intents end to end
python3 -m pytest tests/  # or run test functions directly
```

## Get a test token (for automated tests / MCP clients)
```bash
curl -X POST $BASE/api/eval/token -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
# -> {"token":"...","user":{...}}
```
Use it as `Authorization: Bearer <token>` on `POST /mcp`:
```bash
curl -X POST $BASE/mcp -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
curl -X POST $BASE/mcp -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_menu","arguments":{"restaurant_id":"R001"}}}'
```
Works with MCP Inspector / Cursor / Claude Desktop remote MCP config pointing at `$BASE/mcp` with the Bearer header.

## Eval results (M6)
`python3 evals.py` runs 30 sample intents end to end. Latest run (`eval_results.json`):
- Intents run: 30, passed: 30, constraint violations: 0
- Avg tool calls: 4.43, avg latency: 0.5 ms (in-process), cost: ₹0 (deterministic agent, no LLM key needed)
- One honest failure found while building: early agent picked dishes over the user's stated budget when the first restaurant had no match; fixed by filtering `max_price` in `get_menu` and checking `max_total` in evals.

## Deploy
Any Python host. Start command: `python3 app.py` with `PORT` env set (Render/Railway/Fly free tier). No dependencies, no database needed for demo scale; state is in-memory per instance.

## Architecture
See `ARCHITECTURE.md`.

## Feature status
- M1 Auth/profile: done (token per user, diet/allergens/city/budget)
- M2 Commerce API: done (filters, ETA, lifecycle, closed rules)
- M3 MCP server: done (8 tools, per-user Bearer, confirmation flow)
- M4 Genie agent: done (multi-turn edits, clarifying/preview, yes before order)
- M5 Guardrails: done (allergen, diet, budget warn, injection stripping)
- M6 Evals: done (30 intents, see eval_results.json)
- G1 Streaming/tool trace: tool trace visible in UI; token streaming not implemented
- G2 Preference memory: not implemented
- G3 Live tracking push: status polling via track_order; SSE not implemented

## AI usage log
AI tools were used for code generation and debugging. I reviewed the code, ran tests/evals, deployed it, and can explain the guardrails, confirmation flow and architecture in the walkthrough.

## Env example
PORT=8000
