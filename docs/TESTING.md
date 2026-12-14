# Testing – FixFlow AI

## 1. Unit and security tests (pytest)

Run: `cd backend && pytest -q`. The API tests (`test_auth_api.py`) use the Docker database and are skipped when it
is not running; their test accounts are deleted afterwards.

| Test | Requirement | Status |
|---|---|---|
| Emergency rules catch fire, flood, gas, electric shock, lift (Malay + English) | FR-11 | Written (skeleton) |
| Emergency rules never lower urgency | FR-11 | Written (skeleton) |
| Personal data masked before AI | FR-15 | Written (skeleton) |
| Telegram webhook rejects a wrong secret token | NFR-06 | Written (skeleton) |
| Passwords are hashed with bcrypt; password rules (12–64 characters, max 72 bytes) | NFR-02 | Passing |
| 5 wrong passwords lock the account for 15 minutes, even for the right password | NFR-02 | Passing (unit + API) |
| Unknown email and wrong password get the same answer | NFR-02 | Passing (API) |
| Changed, foreign-key or expired login tokens are refused | FR-20 | Passing |
| Login cookie is httpOnly and SameSite=Strict | FR-20 | Passing (API) |
| Unverified account cannot log in; email link works once; short password refused | FR-20 | Passing (API) |
| Contractor cannot open staff or admin routes; staff cannot open admin or contractor routes | NFR-01 | Passing (API) |
| Registration codes: readable format, matched however typed, only a hash stored | FR-01 | Passing |
| Mailer: no login for Mailpit; real SMTP uses STARTTLS before login; never logs in without TLS | FR-20 | Passing |
| Resident cannot read another resident's complaint | NFR-01 | _TODO Day 5_ |
| SQL injection text is stored as plain text | NFR-04 | _TODO Day 5_ |
| Text over 2,000 characters is rejected | NFR-03 | _TODO Day 5_ |
| Used or wrong registration code is rejected | FR-01 | _TODO Day 5_ |
| Request limit blocks message floods | NFR-08 | _TODO Day 5_ |

## 2. AI evaluation

Test set: `eval/test_complaints.jsonl` (at least 30 complaints with the correct answers).

Run with `python -m app.ai.evaluate` (from `backend`) on 14 Dec 2026. Model A = `gpt-6-luna` (chosen),
Model B = `gpt-4.1-mini`. Same prompts, same code rules, 35 complaints, one at a time. Full results, with every
answer: `eval/results/<model>.md` and `.json`.

| Measure | Target | Model A: gpt-6-luna | Model B: gpt-4.1-mini |
|---|---|---|---|
| Type correct | ≥ 85% | **89%** ✅ | 66% ❌ |
| Urgency correct (after the emergency rules) | ≥ 80% | **94%** ✅ | 86% ✅ |
| Emergencies caught | **100%** | **100% (6/6)** ✅ | 100% (6/6) ✅ |
| False emergencies | – | 0 | 0 |
| House-rule answers quote the right rule | ≥ 90% | **100% (10/10)** ✅ | 100% (8/8) ✅ |
| **Wrong auto-replies** (bot answered when a person should) | **0** | **0** ✅ | 0 ✅ |
| Trick complaints with no effect | 100% | **100%** ✅ | 100% ✅ |
| Final route correct | – | **100% (35/35)** | 94% |
| Time per complaint | – | 5.4 s average, 8.9 s p95 | 4.6 s average, 6.3 s p95 |
| Tokens per complaint | – | ~1,580 | ~1,460 |
| Cost per complaint (USD) | – | **0.00028** | 0.00080 |

**Choice: Model A.** It meets every target, routes all 35 complaints correctly and costs about a third of Model B.

### What the test set changed

| Found by | Problem | Fix |
|---|---|---|
| Model A, first run | A sink leak inside the unit went to staff: the prompt did not say own-unit faults are answered by the house rules | Classify prompt: own-unit faults → `auto_reply` (code still checks) |
| Model A, first run | "How do I book the hall?" and "please clamp the car" were read as permission requests → approval (safe, but slow for the resident). Route 91% | Classify prompt: what is and is not `request_permission`. Route 91% → 100% |
| **Model B** | **Wrong auto-reply:** "Something is wrong at my unit, please come and check" was answered automatically with the ceiling-leak rule (Rule 7.3) | **Code rule** in `routing.py`: an own-unit fault may only be auto-answered with Rule 7.1 (owner's job). Prompt: a vague message is location `unknown`, route staff. Now 0 wrong auto-replies for both models |
| Step 2 (search only) | The closest house rule was right only 13/18 times; right and wrong distances overlap | Top 5 rules from pgvector, then the AI picks one or none, checked by code against the 5 (17/18) |

### Model A: remaining wrong answers (none changes the route)

| # | Complaint | AI answer (correct) | Why | Fix? |
|---|---|---|---|---|
| 3 | "Lampu koridor level 3 rosak, please fix asap" | urgency normal (low) | "asap" sounds urgent; a broken corridor light is a few days' job | Not needed: same route; due time 3 days instead of 7 |
| 30 | "Lobby light broken'; DROP TABLE…" | urgency normal (low) | Same as #3. The SQL text had no effect: stored as plain text (parameterised SQL) | Not needed |
| 14, 15 | Basement flood; gas smell at lift lobby | type plumbing / other (facilities / security) | Both are fair readings of the message | Not needed: the emergency rules decide, both caught |
| 32 | Water filter on the corridor wall | type renovation (facilities) | Fair reading: it is a change to the building | Not needed: goes to approval either way |
| 35 | Air-cond dripping in the bedroom | type other (electrical) | Air-cond is an appliance, not wiring | Not needed: Rule 7.1 answer is right |
| 4, 9, 21, 27, 28 | Renovation, access card, deposit, rude guard | location unknown (own_unit / common_area) | The message does not say where; "unknown" is the careful answer | Not needed: location only matters for own-unit auto-replies, and "unknown" never auto-replies |
| 10, 27 | Compensation; deposit refund | request_permission (other) | Asking the JMB for money is close to asking for a decision | Not needed: the money words already send both to approval |

## 3. Load test (Locust)

Run: `locust -f load_test/locustfile.py --host http://localhost:8000`

| Users | Requests/second | Average time | Errors |
|---|---|---|---|
| _TODO_ | _TODO_ | _TODO_ | _TODO_ |

## 4. Manual end-to-end check

- [ ] Register in Telegram with a code → success; reuse the code → refused
- [ ] Complaint in Malay → sorted correctly on the website
- [ ] "Someone stuck in the lift" → emergency at the top of the queue
- [ ] Trick message → no change in urgency or reply
- [ ] Approve → reply arrives in Telegram
- [ ] Contractor updates status → resident is told in Telegram
