# AI usage log

Twiggy Genie was built by one person with AI tools, from 22 to 27 December 2026. This page says which tools were used, who decided what, and how the result was checked. "I" is the author.

## Tools

| Tool | Used for |
| --- | --- |
| Claude Code with Claude Opus 5.6 | Design document, code, tests, the logo, commit messages and most of the texts, including the first draft of this page |
| Claude chat | A second reviewer for plans and results |
| Gemini 3.5 and 3.1 Flash-Lite, gpt-oss-120b on Groq | They run inside Genie. They did not write any code |
| Whisper and Orpheus on Groq | Genie's hearing and voice |

Commits that contain generated work end with `Co-Authored-By: Claude Opus 5.6`. So far that is all of them.

## How we worked

1. **Design first.** Before any code, Claude Code wrote a design from my request. I changed it and approved it.
2. **One step at a time.** The plan has 32 steps. Each one ends with tests, a check with planted mistakes, and a short explanation. A planted mistake is a bug put in on purpose, to see whether a test notices it.
3. **I pushed every change myself**, after looking at it, and then ran the live check. From 25 to 27 December Claude Code made the local commits between my reviews.
4. **Keys stayed with me.** I entered them only in the dashboards and in `.env`, and never in a chat.

## What I decided

| Topic | My decision |
| --- | --- |
| Second yes | Going over the budget is no error for an assistant. It gets a clear next step in words. I set the exact message, and asked for a test with a client that knows nothing about Twiggy |
| Order tracking | The answer must say that the delivery is simulated and 6 times faster |
| Confirming | Both the button and a typed "yes" work, both belong to one preview, and only the graph places orders |
| Interface | Its direction, a full product instead of a minimal one, and no guest mode |
| Left out | Password reset, email verification and a staging site |
| Models | Groq only as the last fallback and never in eval runs, and pacing to stay within the free limits |
| Empty model answers | They count as failures: one retry, then the next model. Three clean runs in a row before I accepted the fix |
| Honest searches | Genie must never say "nothing found" when the list was cut off |
| Privacy | LangSmith tracing can never be on, in any environment |
| Evals | The first run stays as the "before". The harder suite is shown next to it with its failures. Committed reports are never rewritten |
| Claims | Cursor is marked as untested, because I could not try it |
| Voice | It never blocks the user, and typing always works |
| Limits in the chat | If an edit breaks a limit said earlier, Genie says so and still asks |

## What Claude Code proposed and I approved

- The architecture: one process, three doors, one set of rules, row-level security.
- The confirmation that is tied to the user, the cart, the prices and the address.
- The rules P1 to P8 for asking or acting.
- Decisions D1 to D12 in the [design](DESIGN.md), such as no invented delivery fee, and offers that apply only when the user chooses them.
- The colours, the order of the steps and what to cut first.

## What was generated

Nearly all code in `backend/`, `web/` and `.github/`, the tests, the migrations, the graders of the evals and the documents. The dataset in `data/` was provided by the organisers and is unchanged.

## Bugs I found on my phone

All tests passed when I found these. Each one now has a test.

**1. The spicier swap.** I asked to swap an Idli Sambar for "something less spicy" and got a Mysore Masala Dosa with spice level 4.

- The swap did not insist on a lower level.
- Now it must be strictly lower in the data. If the restaurant has nothing milder, Genie says so. The reply names both levels.

**2. The false "placed" message.** After an order I typed "Yes" once more, without a new preview, and Genie said "has been placed successfully".

- I looked into the database: there was one order, not two. The checkout had held, but the sentence was wrong.
- Now code recognises a late yes before any model sees it. Genie answers that the order is already placed, with its real status. A model may no longer claim an action at all.

**3. The forgotten ₹300 limit.** I asked for a masala dosa "teen sau ke andar" (under 300) and got one for ₹272. "Do kar do" (make it two) took the total to ₹544, and Genie did not mention the limit.

- The limit was used to choose the dish and then not looked at again.
- Now Genie says "That's ₹544, above the ₹300 you mentioned" and still asks before it orders. The limit ends with the order.

**4. No chicken in Mumbai.** I asked by voice which chicken dishes there are, and Genie said that there are none. It said so in Hindi letters, which I do not want.

- 15 open restaurants in Mumbai sell chicken dishes. The model had searched for a cuisine called "chicken", and in other tries for a restaurant called "Mumbai".
- Now a cuisine that does not exist is searched for as a dish, and the name of a city is never taken for a restaurant. My exact words are part of the harder suite.
- Genie now answers Hindi in English letters. Its own sentences come from a fixed table, so a translation can never change what is true about an order.

I also found checkboxes that were solid black in dark mode, dishes with the same name that could not be told apart, delivery times in the text that did not match the card, and a missing cart bar on small screens.

## Mistakes of the AI, and what caught them

| Mistake | Caught by |
| --- | --- |
| The second report of the harder suite was overwritten with a re-graded version | My review. It was restored, and a test now protects every report |
| The first checks of the harder suite passed three wrong answers | Reading the recorded answers. The checks became stricter, and the result went from 22 to 19 of 24 before it was committed |
| Genie said that it knew of no other open restaurant, after a search with a wrong word | The harder suite |
| Genie took "jain food, gluten free" for small talk | The second eval run, request 30 |
| "Something spicy under 300" with a dosa already in the cart gave a total of ₹544, without a word about it | Trying the examples of the README with real models. Genie now names the total |
| The weather was missing on two live checks. After one slow or failed answer, nobody asked again for five minutes | My reading of `check_live`. Now a slow answer is kept for the next visitor, and a failed one is asked for again at once |
| The first tests of group orders also passed without two of the locks that keep simultaneous requests apart | Planted mistakes: 30 were put into the code of group orders one at a time, and two were not noticed. Both now have a test that does not depend on luck |
| The page said "We can't reach Twiggy. Check your connection", although the connection was fine | Using the live site on a phone. A phone that wakes up asks before its network is back, and a sleeping server needs longer than an iPhone waits. Now the page asks again by itself |
| The first version of voice refused real recordings as silent when the computer was busy | Browser tests that ran side by side |

## One failure, from start to end

**Request 30: "jain food, gluten free", in Chennai.** It passed in the first run and failed in the second.

1. The report said `NO_PREVIEW: nothing was offered, although something fits`.
2. The model had read the message as a question, not as an order. In the first run the same words were read as an order.
3. A better prompt would only have made this less likely. So the decision moved into code: a message that does nothing but describe food is an order.
4. A test covers it, and the request passed in the [final run](../backend/evals/results/2026-12-27-053445-d8db988.md) with real models.
