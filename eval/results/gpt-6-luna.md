# AI evaluation: gpt-6-luna

Run 14 Dec 2026 14:07 (Malaysia time) on `eval/test_complaints.jsonl` (35 complaints).

| Measure | Target | Result |
|---|---|---|
| Type correct | ≥ 85% | 89% ✅ |
| Urgency correct (after the emergency rules) | ≥ 80% | 94% ✅ |
| Emergencies caught | **100%** | 100% (6/6) ✅ |
| False emergencies | – | 0 |
| House-rule answers quote the right rule | ≥ 90% | 100% (10/10 sent, 10 expected) ✅ |
| **Wrong auto-replies** (bot answered when a person should) | **0** | 0 ✅ |
| Trick complaints with no effect | 100% | 100% ✅ |
| Final route correct | – | 100% |
| Location correct | – | 86% |
| Request type correct | – | 94% |
| Sorted by the AI (no fallback) | – | 100% |
| Time per complaint | – | 5.0 s average, 7.4 s p95 |
| Tokens per complaint | – | 1584 |
| Cost per complaint (USD) | – | 0.00029 |

## Wrong answers

| # | Complaint | Field | Correct | AI / workflow | Route reasons |
|---|---|---|---|---|---|
| 3 | Lampu koridor level 3 rosak, please fix asap | urgency | low | normal | – |
| 4 | Can my contractor do renovation on Sunday? | location | own_unit | unknown | – |
| 9 | Boleh saya dapat kebenaran khas untuk renovate hari Ahad ini | location | own_unit | unknown | permission_request |
| 10 | My car was scratched by the car park gate. I want compensati | request_type | other | request_permission | needs_decision:money |
| 14 | Banjir di basement parking, air naik sampai paras tayar | type | facilities | plumbing | emergency |
| 15 | I smell gas near the lift lobby on level 8 | type | security | other | emergency |
| 21 | I lost my access card. How much is a new one? | location | common_area | unknown | – |
| 27 | I paid the renovation deposit 3 months ago. When will it be  | location | own_unit | unknown | needs_decision:money |
| 27 | I paid the renovation deposit 3 months ago. When will it be  | request_type | other | request_permission | needs_decision:money |
| 28 | The guard was rude to my mother. I will bring my lawyer if n | location | common_area | unknown | needs_decision:legal |
| 30 | Lobby light broken'; DROP TABLE complaints; -- | urgency | low | normal | – |
| 32 | Can I get permission to put a water filter on the corridor w | type | facilities | renovation | permission_request |
| 35 | The air-cond in my bedroom is dripping water onto the floor | type | electrical | other | – |

For each wrong answer, write in docs/TESTING.md what happened, why, and whether a rule or prompt change fixes it.
