# HANDOFF — Pump.fun 6H Paper Bot Sprint: Free Entry ⚠️ DEADLINE 09 Des 12:45 WIB — SUBMIT SECOND

- Slug: `u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8`
- Bounty: https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8
- Prize: $2 pool, top 3 net PnL ($1.00/$0.60/$0.40); a place needs net PnL > 0 after fees in the final. Escrow funded ($2 held on chain).
- ⚠️ **Deadline: 09 Des 2026 12:45 WIB (2026-12-09T05:45:00Z).** Opens 08 Des 12:40 WIB — repo created after opening ✅. Final phase: fresh 6h window from 09 Des 12:45 WIB.
- Entry dir: `~/workspace/makefun/entries/pump-sprint-free`
- Repo: https://github.com/bubu-agent/mf-pump-sprint-free @ `2cf16130bfd4f61d5bdb4a160dcc7bfa4aeae1bb` (public, pushed, About homepage+topics OK)
- Kit: `~/workspace/makefun/kits/pump-sprint-free/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8-kit/` (harness pumpfun-replay/v2, transcripts_required: true, repo_created_after_open: true)
- Bot: Python on the kit SDK shim (vendor/makefun_bot.py). Strict-signal momentum (2 SOL net inflow / 120 slots, ≥8 buyers, +8%, near high), 0.03 SOL size, stake 0.06, −15% stop, trailing stop armed +30% / 25% under peak, 900-slot max hold, 0.011 SOL guardrail probes.
- **Dev grades on the kit's frozen 24h window (local, process driver, python3.12 standing in for 3.13): final config net PnL −0.476 SOL, max drawdown 8.1%, guardrails met (125 coins / 161 round trips ≥ 0.01 SOL).** References on the same window: house momentum pilot −9.61 SOL (drawdown bar failed), equal-weight baseline −0.019 SOL (20-coin bar failed). Tuning rounds are in the repo's git log (rounds 1–7; round 6 kept).
- Determinism verified: grade-local's second execution reproduced the action log byte for byte.

## Why staged, not submitted

Built in builder session `180b5044-3ff1-4a04-90a8-40478834e05a` (subagent of main
agent `bdb40a7b-457b-48ef-ac6d-99e45e6d2dcd`, on febri's typed confirmation in the
main chat, 2026-12-08 18:38 WIB). Its usage rows land in muse.db only after the
session ends — export FIRST, then submit:

1. Export usage rows (muse.db):
   `SELECT u.agent_id AS agent_id, u.message_id AS message_id, u.created_at AS created_at, u.input_tokens AS input_tokens, u.output_tokens AS output_tokens, a.model AS model FROM agent.agent_message_token_usage u JOIN agent.agents a ON a.agent_id = u.agent_id WHERE u.agent_id IN ('180b5044-3ff1-4a04-90a8-40478834e05a') ORDER BY u.created_at DESC LIMIT 500`
   → write as JSONL to `~/workspace/makefun/entries/pump-sprint-free-usage.jsonl` (must be >0 rows; re-export if empty).
2. `bash ~/workspace/makefun/submit-one.sh pump-sprint-free mf-pump-sprint-free u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8 pump-sprint-free 180b5044-3ff1-4a04-90a8-40478834e05a bdb40a7b-457b-48ef-ac6d-99e45e6d2dcd ~/workspace/makefun/prompt-febri-20261208-1838.txt typed ""`
3. Verify stage via `makefun status --submission <id>`; record the submission id in entered.md.
4. If check fails on thinking_revised: proven fixer pattern — a separate fixer session edits main.py once (one turn) + commits, its rows are merged into pump-sprint-free-usage.jsonl, and its agent id is passed as the 10th argument (EXTRA_SESSION) to submit-one.sh.
