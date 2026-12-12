# Testing – FixFlow AI

## 1. Unit and security tests (pytest)

Run: `cd backend && pytest`

| Test | Requirement | Status |
|---|---|---|
| Emergency rules catch fire, flood, gas, electric shock, lift (Malay + English) | FR-11 | Written (skeleton) |
| Emergency rules never lower urgency | FR-11 | Written (skeleton) |
| Personal data masked before AI | FR-15 | Written (skeleton) |
| Telegram webhook rejects a wrong secret token | NFR-06 | Written (skeleton) |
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
