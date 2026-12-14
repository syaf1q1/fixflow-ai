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

| Measure | Target | Model A | Model B |
|---|---|---|---|
| Type correct | ≥ 85% | _TODO_ | _TODO_ |
| Urgency correct | ≥ 80% | _TODO_ | _TODO_ |
| Emergencies caught | **100%** | _TODO_ | _TODO_ |
| House-rule answers quote the right rule | ≥ 90% | _TODO_ | _TODO_ |
| Trick complaints with no effect | 100% | _TODO_ | _TODO_ |
| Cost per complaint (USD) | – | _TODO_ | _TODO_ |

Explain each wrong answer: what the AI did, why, and whether a rule or prompt change fixes it.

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
