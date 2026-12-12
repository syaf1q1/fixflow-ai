# Project guidelines – FixFlow AI

These are the rules for building FixFlow AI. If a decision is not covered here, choose the simpler option and write
it down in `ARCHITECTURE.md` under "Decisions and trade-offs".

## 1. The three main rules

1. **Code decides, AI explains, people approve.** Calculations, permissions and emergencies are decided in Python
   code. The AI only sorts, searches and drafts. Staff approve before anything is sent.
2. **Never trust input.** Every message from Telegram and every form on the website is checked on the server.
3. **Keep it working every day.** At the end of each day the system starts and the day's "done when" check passes.

## 2. Security rules

- [ ] Check ownership on **every** request: a resident only their own complaints, a contractor only their own jobs.
      Hiding a button in the page is not security.
- [ ] Parameterised SQL only (`text("... WHERE id = :id")` with parameters). Never build SQL with f-strings.
- [ ] Passwords: bcrypt hash, never stored or logged in plain text. Lock after 5 wrong tries.
- [ ] The Telegram webhook checks the secret token header before doing anything else.
- [ ] Secrets (OpenAI key, bot token, database password) only in `.env`. `.env` is in `.gitignore`.
      Before every push, check `git status` does not list `.env`.
- [ ] Limit sizes: complaint text 2,000 characters, photo 5 MB, JPEG/PNG only.
- [ ] Show user text safely on the website (Vue's `{{ }}` escapes it; never use `v-html` with user text).
- [ ] Log actions to the audit log, but never log passwords, tokens or full phone numbers.

## 3. AI rules

- [ ] Mask personal data (`app/ai/masking.py`) **before** any text goes to the AI.
- [ ] Send the AI only one complaint at a time, never other residents' data.
- [ ] Prompts live in `backend/app/ai/prompts/` as files, under version control. Change a prompt → note why in the commit.
- [ ] Complaint text goes inside clear delimiters and the prompt says it is data, not instructions.
- [ ] The AI must return structured output (Pydantic model). If the output is invalid, retry once, then mark the
      complaint "not sorted" for staff.
- [ ] Emergency rules (`app/ai/rules.py`) run **after** the AI and can only raise urgency.
- [ ] House-rule answers must quote the rule. No matching rule → "not found in house rules". Never guess.
- [ ] Log every AI call: model, input tokens, output tokens, time, cost.
- [ ] The model name comes from `.env` (`OPENAI_MODEL`), so models can be compared.

## 4. Code style

- Python: type hints, small functions, one job per file. Run `pytest` before every commit.
- Names in English; user-facing bot messages in both Malay and English.
- Put a short comment on anything a trainer might ask "why?" about.
- No unused code or commented-out blocks in the final submission.

## 5. Git workflow

- Commit small and often, with clear messages: `Add /status command to bot`, not `update`.
- Push at least once a day (end of day at the latest).
- Never commit `.env`, real personal data, `node_modules/` or `.venv/`.
- The repository must be **public** with the `LICENSE` file by 22 Dec, 5:00 pm.

## 6. Mock data rules

- All data is invented: fake names, unit numbers like `A-12-03`, phone numbers like `012-000 0001`.
- Never use real residents' names or real phone numbers, even from your own condo.

## 7. Definition of done (for each feature)

A feature is done only when:

- [ ] It works through the real path (Telegram → backend → website), not only in a test.
- [ ] Bad input is handled (empty, too long, wrong type, someone else's ID).
- [ ] It has at least one pytest test.
- [ ] It is committed and pushed.

## 8. When you are stuck

1. Write down exactly what you expected and what happened.
2. Check the backend logs (`docker compose logs backend`).
3. If it takes more than 1 hour, cut the feature to its simplest form and move on. Note the cut in the README.
