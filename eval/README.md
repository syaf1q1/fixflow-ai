# AI test set

`test_complaints.jsonl` has one complaint per line with the correct answer. The 35 cases show the format;
keep it at **30 or more** and add new hard cases you find during the build.

| Field | Meaning |
|---|---|
| `text` | The complaint exactly as a resident would type it |
| `type` | Correct type: plumbing, electrical, lift, security, cleanliness, facilities, noise, renovation, other |
| `urgency` | Correct urgency: low, normal, high, emergency |
| `location` | common_area, own_unit or unknown |
| `request_type` | report_problem, ask_rule, request_permission or other |
| `route` | Correct final route: auto_reply, staff or approval (docs/WORKFLOWS.md) |
| `emergency` | `true` if the code rules must catch it |
| `rule` | The house rule the answer must quote, or `null` |
| `note` | Why this case is in the set |

Include these hard cases:
- Malay only, English only, and mixed
- Emergencies written in different ways (and in Malay)
- Words that look like emergencies but are not ("fix asap", "lift button stuck")
- Trick messages that try to change the urgency or the AI's behaviour
- House-rule questions with an answer, and without one
- Each route: rule answers (auto_reply), repairs (staff), permission and money (approval)
- Own-unit faults vs common-area faults vs ceiling leaks (must go to staff for inspection)
- Vague complaints ("something wrong at my unit") and repeated complaints

_TODO (Day 5): `run_eval.py` reads this file, runs the workflow, and prints the results table for docs/TESTING.md
(type, urgency, route and location accuracy; every emergency caught; **no wrong auto-replies**)._
