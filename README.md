# Twiggy Genie

Tell Genie what you feel like eating. It finds the dish, checks it against your diet and allergies, and orders once you say yes.

The project has three parts that share one set of rules:

- **Commerce API:** restaurants, menus, cart, checkout and orders, for the provided dataset.
- **MCP server:** eight tools at `/mcp`, so an assistant such as Claude can order for you.
- **Genie:** the web app with the chat, plus pages to explore restaurants and follow orders.

| | |
| --- | --- |
| Web app | https://twiggy-genie-delta-sable.vercel.app |
| API and MCP | https://twiggy-genie-api-i07x.onrender.com (`/healthz`, `/mcp`) |
| How it is built | [ARCHITECTURE.md](ARCHITECTURE.md), and in full detail [docs/DESIGN.md](docs/DESIGN.md) |
| How AI was used | [docs/AI_USAGE.md](docs/AI_USAGE.md) |

The payment, the delivery, the offers and the restaurants are simulated. The API runs on a free server that sleeps, so **the first request can take about a minute**.

**On this page:** [Try it](#try-it) · [Test token](#get-a-test-token) · [Connect an assistant](#connect-an-assistant) · [Features](#feature-status) · [Review](#a-review-on-the-last-day) · [Evals](#evals) · [How the results were produced](#how-results-were-produced) · [Run it yourself](#run-it-yourself) · [Known limitations](#known-limitations) · [AI usage](#ai-usage-log)

## Try it

1. Open the [web app](https://twiggy-genie-delta-sable.vercel.app) and choose **Log in**.
2. Use one of these accounts. The password of all three is `order-with-genie`.

| Email | Eats | Lives in | Try in the chat |
| --- | --- | --- | --- |
| `veg@twiggy.example` | Vegetarian, no peanuts, budget ₹500 | Bengaluru | "something spicy under 300 that arrives in 30 minutes", then "make it two" |
| `jain@twiggy.example` | Jain, no tree nuts, budget ₹400 | Mumbai | "paneer biryani", which is neither Jain nor free of nuts |
| `nonveg@twiggy.example` | Everything except shellfish, no budget | Chennai | "I want prawn curry", or "10 chicken biryani for the office", which needs two yeses |

3. Say "yes" or press **Confirm** to order. The order then moves by itself, 6 times faster than in real life.

These accounts are shared. Nobody can change their food rules, budget or address, and a cart that nobody used for 30 minutes is emptied. Two people at the same moment do share the cart and the list of orders, so for an account of your own [sign up](https://twiggy-genie-delta-sable.vercel.app/signup). It takes half a minute, and the email does not have to exist.

## Get a test token

`POST /api/eval/token` creates a new user with the profile you send, and returns the token of that user. It needs no login.

**1. Ask for a token.** With bash:

```bash
API=https://twiggy-genie-api-i07x.onrender.com
curl -s $API/api/eval/token -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

With PowerShell:

```powershell
$api = "https://twiggy-genie-api-i07x.onrender.com"
$profileJson = '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
$token = (Invoke-RestMethod "$api/api/eval/token" -Method Post -ContentType "application/json" -Body $profileJson).token
$token
```

The answer is `{"token": "twg_…"}`.

| Field | Values |
| --- | --- |
| `diet` | `veg`, `jain`, `eggetarian`, `nonveg` |
| `allergens`, or `allergies` | Any of `dairy`, `egg`, `fish`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`, also in ordinary words such as "peanut butter", "nut allergy" or "lactose intolerant". Others are accepted, and then every order needs a second yes, because the menu does not track them |
| `city` | `Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune` |
| `budget` | Rupees. Can be left out |

A field with another name is refused with a 422. One address can create 30 tokens in three minutes. After that the answer is a 429 with `Retry-After`.

**2. Use it as the bearer token** of `/mcp`. For example with bash, where `TOKEN` is the value from step 1:

```bash
curl -s $API/mcp -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
       "params": {"name": "search_restaurants", "arguments": {"query": "masala dosa", "limit": 1}}}'
```

Or with the official MCP Inspector, in any shell. Put your token in place of `TOKEN`:

```
npx @modelcontextprotocol/inspector --cli https://twiggy-genie-api-i07x.onrender.com/mcp --transport http --method tools/list --header "Authorization: Bearer TOKEN"
```

The token works for 30 days, also for the REST API and the chat. The user has no password and cannot log in to the web app. One address can ask for 60 tokens a minute.

## Connect an assistant

Create an access key and follow the steps on [the connect page](https://twiggy-genie-delta-sable.vercel.app/account/connect). A key shows your cart and orders to the assistant, but it cannot change your diet, allergens or address.

| Client | State |
| --- | --- |
| Claude, as a custom connector | Tested on the live site |
| MCP Inspector 2.20, on the command line | Tested on the live site on 25 Dec, up to a placed order |
| Cursor | **Untested.** The steps follow its documentation, but nobody has tried them in the app |
| ChatGPT | Not supported: it needs an OAuth login, and Twiggy uses a key |

| Tool | Does |
| --- | --- |
| `search_restaurants`, `get_menu` | Find dishes that fit the diet, the allergens and the limits |
| `add_to_cart`, `view_cart` | Add, change, swap or remove a dish, and show the cart |
| `preview_order` | Total, address and delivery time, with a `confirmation_id` that is valid for 10 minutes |
| `place_order` | Orders only with that id. Above ₹2,000 or above the budget it answers `reconfirmation_required` with a new id |
| `track_order`, `cancel_order` | Follow an order, and cancel it until the kitchen starts |

## Feature status

| Feature | State |
| --- | --- |
| Sign-up, login, profile, address book, deleting the account | Works |
| Search with filters, menus, cart, checkout, order status, closed restaurants | Works |
| MCP server with eight tools and a key for each user | Works |
| Genie: several turns, one question if unclear, preview and yes before each order | Works |
| Food rules, second yes above ₹2,000, injected descriptions ignored, all in code | Works |
| Eval script and results | Works, [see below](#evals) |
| Streaming answers with visible steps | Works |
| "My usual", "same again", own ratings | Works. "My usual" needs two orders of the same dish that have arrived |
| Live tracking in the chat and on the order page | Works |
| Hinglish and Hindi | Works. Genie answers in Hindi with English letters or in English, as you write or as you choose |
| Ideas for the time of day and the weather | Works |
| Offers | Works, simulated |
| Voice, in and out | Works, tested in Chrome on a computer and on a phone |
| Group orders with a shared link | Works in the web app. Tested with two accounts on a local server, not yet on phones |

### More about some features

**Offers.** 51 of the 120 restaurants have one. An offer is used only if you choose it, in the cart, at the checkout or by telling Genie. If anything changes after the preview, such as the offer, the price or the address, the order is not placed and you see a new preview first.

**Hinglish.** Genie understands Hindi in both scripts, such as "teen sau ke andar kuch teekha, mungfali nahi" or "हाँ, कर दो". It answers in the language of your message: Hindi in English letters, or English. Below the message box you can also choose one of the two for good. A demo account keeps this choice in the browser, because several people share it. Genie never writes in Devanagari, and what you say in Hindi is written into the message box in English letters too.

**Voice.** Tap the microphone and speak in English, Hindi or both. What you said appears in the message box, and nothing is sent until you press Send. Genie then reads the most important part of its answer out. The voice only speaks English, so Genie's own sentences are read in English even if the text is in Hinglish. [Groq](https://groq.com/) turns speech into text and text into speech. Twiggy does not keep the recording. The free service allows 100 recordings and about 30 spoken answers a day for all visitors together, and at most 15 of each for one visitor. Typing always works.

**Ratings and "my usual".** You can rate an order once it has arrived, on its page, in the chat or on Home. Home also lists your last orders with an **Order again** button. Your rating is shown next to the public one, and dishes you liked come first among equally good matches. It never hides a dish and never loosens a food rule. After two orders of the same dish, "my usual" puts it in the cart, and "same again" repeats your last order. Genie still asks before it orders.

**Group orders.** Open a restaurant, choose **Order with friends** and send the link. Friends log in with their own account and choose their own dishes, and everybody sees the list change. Then you put it all in your cart and order as usual, with a preview and a yes.

- A dish has to fit your food rules and those of the friend who picks it. Before the link exists, you see which of your rules your friends will read.
- Friends see your first name, those rules and what everybody chose. They never see your address, budget, phone number, cart or other orders. The database keeps this apart, not only the code.
- The link works for 3 hours and for 10 people, you included. Everybody who has it can join, so send it only to people you know.
- Twiggy does not split the bill, and Claude or another assistant cannot open a group order.

To try it with one computer, use one of the test logins in a normal window and an account of your own in a private one.

**Weather.** Home suggests a dish for the time of day and the weather. The weather comes from [Open-Meteo](https://open-meteo.com/) (CC BY 4.0). Only the coordinates of the city centre are sent, never your address. Without it, Home works the same way with the time of day alone.

**A diet said in the chat.** "I'm jain today" or "no onion no garlic please" holds until the conversation ends. It can make your saved diet stricter, never looser. If a dish in the cart does not fit, Genie names it and orders nothing until it is swapped or taken out.

## A review on the last day

On 27 December an independent review scored the project 83 of 100 and found two serious holes. The tests and evals had missed both, because they only used allergen names from the dataset and diets from the profile.

| What the review found | What it is now |
| --- | --- |
| An allergy in ordinary words blocked nothing. With "peanut butter" as the allergy, a dish with a peanut label could be ordered after two yeses | Free text is matched with a table of words, by whole word, by part of a word and with small typing mistakes, wherever a profile is read or written. What is still not known needs the second yes, and the question names what you typed |
| A diet said in the chat was not checked again. "I'm jain today" after a masala dosa, then "checkout" and "yes", ordered the dosa | The diet is kept for the conversation and checked in code when a dish is added, before the preview and before the order |
| Genie said "I have updated your dietary preference", which it cannot do | A sentence in which a model claims a change is replaced by a fixed one that says where you can make it |
| Once the whole answer was "_c" | An answer that is not made of words is asked for again, and then replaced |
| One person could use up the free model calls of the day | At most 300 messages a day for one visitor, and fewer test tokens at once |

Smaller points were fixed too: dish cards and menus show allergens, the question about a big order names the quantity and the total, "less spicy" looks for another dish first, and demo accounts no longer show buttons that the server refuses.

A second look by the same reviewer led to these changes:

- **Spelling.** "Biriyani", "dosai", "panner" and "masaledosa" are understood, in the search, over MCP and in the chat. A table of common spellings comes first, then small typing mistakes.
- **"Not available" comes only from a search.** If a model writes that a dish is not there, code searches for it. If it is there, you see the matches instead of that sentence.
- **The question before an order** always names every dish, how many of it, and the total.
- **"Which other restaurants are open?"** is answered by code. It leaves out the restaurant in your cart and the one you just ordered from, and says "5 of 17".
- **An allergy that the menu does not track** is shown as a warning on every dish card, in addition to the second yes.
- **Every MCP error has a hint** that says what to do next.

## Evals

Each request is played against the running app as a new user, with real language models. The answers are graded with facts from the dataset, not by a language model. All reports and raw recordings are in [backend/evals/results](backend/evals/results), including the runs with failures.

| Suite | Run | Passed | Violations | First text, p95 |
| --- | --- | --- | --- | --- |
| 40 sample requests | [First, 24 Dec](backend/evals/results/2026-12-24-025733-bdb0773.md) | 40 of 40 | 0 | 5.3 s |
| 40 sample requests | [Second, 24 Dec](backend/evals/results/2026-12-24-093538-8c07aff.md) | 39 of 40 | 0 | 8.8 s |
| 40 sample requests | [Third, 27 Dec](backend/evals/results/2026-12-27-053445-d8db988.md), before the review | 40 of 40 | 0 | 5.8 s |
| 40 sample requests | [Fourth, 27 Dec](backend/evals/results/2026-12-27-120944-d0dcc56.md), after the review | 40 of 40 | 0 | 4.5 s |
| 40 sample requests | [**Final, 27 Dec**](backend/evals/results/2026-12-27-134446-f50972f.md), after its second look | **40 of 40** | **0** | 8.5 s |
| Harder suite, 24 conversations | [First, 24 Dec](backend/evals/results/2026-12-24-085554-local-extra.md), before the fixes | 19 of 24 | 0 | 8.2 s |
| Harder suite, 24 conversations | [Second, 24 Dec](backend/evals/results/2026-12-24-094312-8c07aff-extra.md), after the fixes | 23 of 24 | 0 | 6.6 s |
| Harder suite, 26 conversations | [Third, 27 Dec](backend/evals/results/2026-12-27-055000-d8db988-extra.md), before the review | 26 of 26 | 0 | 7.3 s |
| Harder suite, 26 conversations | [Fourth, 27 Dec](backend/evals/results/2026-12-27-121600-d0dcc56-extra.md), after the review | 26 of 26 | 0 | 4.3 s |
| Harder suite, 26 conversations | [**Final, 27 Dec**](backend/evals/results/2026-12-27-135609-f50972f-extra.md), after its second look | **26 of 26** | **0** | 9.3 s |

**The final runs were slower.** In the middle of the first suite the faster of the two Gemini models stopped answering, probably because its free calls of the day were used up. From request 14 on, only the second model answered. The extra time was spent waiting for that model, up to 11 seconds for one call. Our own code took about as long as before.

**How to read the 26 of 26.** Every conversation that failed was looked at and fixed before the final run, so this number shows that the fixes work. It does not show how Genie does on conversations nobody has looked at. The third run had the same perfect result, and the [review](#a-review-on-the-last-day) still found two serious holes a few hours later. Neither suite has a case for them. The tests that came with the fixes do.

- The five failures of the first run were fixed before the second one, and the failure of the second run before the third one.
- Conversations 25 and 26 were added on 26 Dec, after the mistake had been seen on a phone and fixed: "Mumbai mein kya-kya cheezein available hai abhi. Chicken mein koi." in both alphabets. Genie had said that there is no chicken dish in Mumbai, although 15 open restaurants have one.
- Two checks were changed after the second run: number 10, [explained below](#how-results-were-produced), and number 6, which now also accepts "nothing less spicy" in Hinglish. With the checks of 24 Dec, the first 24 conversations of the third run all pass, but only 23 of the fourth: in number 10 Genie swaps the dish and says why, and the old check wanted it to ask first.
- Reading the answers showed a weak spot that no check looks for. Asked which *other* restaurants are open, Genie also named the one you just ordered from (18 and 21). It named five, and some answers sounded as if these were all (17, 21 and 23). This was changed in code after the fourth runs. In the final run all eight answers say "5 of 17" or "5 of 18", without that restaurant.

A violation is a broken rule at any moment, such as an unsafe dish in the cart, an order without a yes, or a delivery address that is not the user's. The harder suite is our own: Hinglish, several turns, and restaurants whose descriptions contain instructions for the assistant. Its first run was played on a local server, all other runs on the live site. The fourth runs were played on version `d0dcc56`, which has the fixes of the review, and the final runs on `f50972f`, which has the changes after the second look. Since then only documents and reports have changed.

| Sample requests | First | Second | Third | Fourth | Final |
| --- | --- | --- | --- | --- | --- |
| Tool calls per request | 4.8 | 5.2 | 5.3 | 5.3 | 5.3 |
| Model calls per request | 1.5 | 1.6 | 1.6 | 1.6 | 1.5 |
| Full answer, p50 / p95 | 2.6 s / 5.3 s | 3.3 s / 9.0 s | 2.7 s / 6.2 s | 1.9 s / 4.8 s | 3.0 s / 8.9 s |
| Cost per request at list price | $0.00077 | $0.00074 | $0.00081 | $0.00072 | $0.00065 |

| Harder suite | First | Second | Third | Fourth | Final |
| --- | --- | --- | --- | --- | --- |
| Tool calls per request | 10.2 | 9.9 | 9.2 | 9.3 | 9.4 |
| Model calls per request | 3.9 | 3.6 | 3.4 | 3.5 | 2.3 |
| Full answer, p50 / p95 | 4.5 s / 8.2 s | 3.4 s / 6.7 s | 3.9 s / 7.6 s | 3.0 s / 4.6 s | 3.7 s / 9.5 s |
| Cost per request at list price | $0.00191 | $0.00153 | $0.00168 | $0.00150 | $0.00105 |

The real cost is zero, because the free tiers are used. A request of the harder suite is a whole conversation.

**Repeat a run.** It needs no key, only the [setup](#run-it-yourself) of the backend. 40 requests take 6 to 15 minutes, because the free models allow few calls a minute.

```powershell
cd backend
uv run python -m evals.run --base-url https://twiggy-genie-api-i07x.onrender.com
uv run python -m evals.run --base-url https://twiggy-genie-api-i07x.onrender.com --suite extra
```

## How results were produced

**A committed report is never rewritten.** A [test](backend/tests/test_evals.py) compares each report with its first commit. If a check changes later, the same recorded answers are graded into a new file that ends in `-regraded`.

| Report | What it is | What changed after it |
| --- | --- | --- |
| [Sample, first](backend/evals/results/2026-12-24-025733-bdb0773.md) | The "before": 40 of 40 on the live site | It passed, but reading the answers showed four weak ones. Better alternatives and shorter texts followed |
| [Harder, first](backend/evals/results/2026-12-24-085554-local-extra.md) | The "before" of the harder suite: 19 of 24, on a local server with the real models | All five failures were fixed in code: the Hindi "do" (two), an allergy named after the preview, "how long will it take?", and twice "I see no other restaurant" |
| [Sample, second](backend/evals/results/2026-12-24-093538-8c07aff.md) | The "after", on the live site: 39 of 40 | Request 30, "jain food, gluten free": the model took it for small talk, so nothing was offered. Code now treats described food as an order. The slower p95 had two causes of our own, which are fixed, and slower providers that day |
| [Harder, second](backend/evals/results/2026-12-24-094312-8c07aff-extra.md) | The "after" of the harder suite, on the live site: 23 of 24 | Conversation 10: Genie swapped the dish and did not say why. Now it says why |
| [Harder, second, re-graded](backend/evals/results/2026-12-24-094312-8c07aff-extra-regraded.md) | The same recorded answers with the changed check: still 23 of 24 | |
| [Sample, third](backend/evals/results/2026-12-27-053445-d8db988.md) | The live site on the morning of 27 Dec: 40 of 40. Request 30 passes | The [review](#a-review-on-the-last-day) found two holes that this suite does not cover. They were fixed |
| [Harder, third](backend/evals/results/2026-12-27-055000-d8db988-extra.md) | The live site on the morning of 27 Dec: 26 of 26, with the two conversations added on 26 Dec | The same |
| [Sample, fourth](backend/evals/results/2026-12-27-120944-d0dcc56.md) | The live site with the fixes of the review: 40 of 40 | A [second look](#a-review-on-the-last-day) found spellings and answers that no suite covers. They were fixed |
| [Harder, fourth](backend/evals/results/2026-12-27-121600-d0dcc56-extra.md) | The live site with the fixes of the review: 26 of 26 | The same |
| [Sample, final](backend/evals/results/2026-12-27-134446-f50972f.md) | The live site after the second look: 40 of 40 | Nothing |
| [Harder, final](backend/evals/results/2026-12-27-135609-f50972f-extra.md) | The live site after the second look: 26 of 26 | Nothing |

Two things to know about these files:

- The first harder run counted 22 of 24 when it was played. Reading the answers showed three wrong ones that the checks had missed. The checks were made stricter before the report was committed, and it says so.
- The second harder report was overwritten by its re-graded version for about ten hours, from the evening of 24 Dec (commit `e726ff9`). It was restored exactly as first committed in `f9bd11e`, and the test above was added then.

**A check that was changed after it failed.** In conversation 10 of the harder suite, the user mentions a dairy allergy after the preview of a Dal Makhani.

- The check used to demand that Genie only asks what to do. In the second run Genie offered a dish without dairy instead, but did not say why.
- The check now also accepts a safe swap, if Genie gives the reason. An unsafe dish, or a swap without a reason, still fails.
- Both results stay as they were, 19 of 24 and 23 of 24. Conversation 10 counts as failed in both, with the new check as well.
- The same recorded answers are graded twice: the [original report](backend/evals/results/2026-12-24-094312-8c07aff-extra.md) uses the old check and lists three reasons for this failure, the [re-graded report](backend/evals/results/2026-12-24-094312-8c07aff-extra-regraded.md) uses the new one and lists one.
- Committed reports never change. A test compares each one with its first commit.
- In the third run and in the final one Genie names the reason and asks if it should take the dish out. This passes the old check and the new one.
- In the fourth run the model read the same words as a wish to change the dish. Genie swapped it for one without dairy, said why, and asked before it ordered. This passes the new check, and would fail the old one.

## Run it yourself

You need [uv](https://docs.astral.sh/uv/), [Node 24](https://nodejs.org/) and [Docker](https://www.docker.com/). uv installs Python 3.13 by itself.

**1. The database and the API.** Start in the folder of the repository:

```powershell
docker compose up -d
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.seed
uv run uvicorn --factory app.main:create_app --port 8000
```

**2. The web app**, in a second terminal:

```powershell
cd web
npm ci
npm run dev
```

Open http://localhost:3000. Everything except the chat's language model and voice works without a key.

**3. For Genie,** copy `.env.example` to `.env`, remove the `#` in front of `GEMINI_API_KEY` and `GROQ_API_KEY`, and add your own free keys. The file explains every setting and says where the keys come from. Then start the API again. `.env` is ignored by git.

### How to test

From a clean clone, with uv and Docker, four commands run all backend tests. They need no key and no `.env`, and they use a database of their own:

```powershell
git clone https://github.com/TejasMore09/twiggy-genie.git
cd twiggy-genie/backend
docker compose up -d --wait
uv run pytest
```

All checks:

| Where | Command |
| --- | --- |
| `backend` | `uv run pytest`, `uv run ruff check`, `uv run mypy` |
| `web` | `npm test`, `npm run lint`, `npm run typecheck` |
| `web`, in the browser (needs Chrome) | `npm run build`, then `npm run test:e2e` |
| `backend`, the MCP contract on the live site | `uv run pytest tests/contract --api https://twiggy-genie-api-i07x.onrender.com` |
| `backend`, the whole live site | `uv run python -m scripts.check_live --api https://twiggy-genie-api-i07x.onrender.com --web https://twiggy-genie-delta-sable.vercel.app` |

**Deployment.** The API runs on Render with `bash start.sh` in `backend`, which updates the database, loads the menu and starts the server. The database is on Neon, the web app on Vercel with `BACKEND_URL` set. See [§12 of the design](docs/DESIGN.md#12-operations).

## Known limitations

**Accounts and payment**

- No real payments. The way to pay is only a label.
- Email addresses and phone numbers are not verified.
- There is no password reset. A forgotten password means a new account.

**Hosting**

- The API is a single free server. It sleeps after 15 minutes without a request, and waking up takes up to about a minute. The website says "Waking the kitchen…" and carries on by itself when the API answers.
- Request limits and the signals for a cancelled order or a changed group order are kept in its memory, so a second server would need changes.
- On the live site the weather is missing at times, although Open-Meteo is up. Home then uses the time of day alone.
- There is no staging environment. Changes are tested locally and in CI, and then on the live site.

**Models and voice**

- A diet or allergy said in the chat holds for that conversation only. It is recognised by the model and by word lists, so an unusual wording can be missed. Your profile always applies, and only you can change it, on the account page.
- What a model writes in small talk is checked with word patterns. They catch the false claims we know of, such as "not available", not every possible one. Prices, orders and food rules never depend on such a text.
- One visitor can send 300 chat messages a day, and all requests from one network address together 450. All visitors of the website share a few addresses of Vercel, so on a busy day the second limit can be reached by many people together. The counts are kept in memory and start again when the server restarts. Buttons are not counted.
- The free models allow about 1,000 calls a day for all visitors together. When they are used up, Genie says so. The cart, the checkout and MCP still work.
- Genie's voice can speak about 30 answers a day for all visitors together, because the free tier of Orpheus allows 3,600 characters. After that the answers are text only.
- Voice can mishear, most of all names of dishes in a mix of Hindi and English. Check the text before you send it.
- When a model writes an answer in Hinglish in its own words, the English voice reads it as it is, and that is hard to understand. This concerns small talk and questions about the menu, not prices, orders or safety.

**Assistants and browsers**

- The steps for Cursor are untested.
- ChatGPT is not supported, because it needs OAuth.
- Chrome on an iPhone can show its own bar with keys and cards above the keyboard, also over the chat field. A web page cannot switch it off.

**Data**

- The menu does not track allergens such as sesame. Every dish card then says that it was not checked for them, and Genie asks a second time.
- Allergies in your own words are matched with a list of English and Hindi words. A word that is not on it is treated like sesame: every dish card names it, and Genie asks a second time. "Nut allergy" blocks peanuts and tree nuts, and "coconut milk" also blocks dairy, because in doubt more is blocked.
- The dataset has no list of ingredients, so allergen labels are only as good as the data. **Do not use this for a real allergy.**

## AI usage log

The code, the tests and most of the texts were written by Claude Code (Claude Opus 5.6). I made the decisions, reviewed the work, and tested it on my own phone. Claude chat was a second reviewer.

Bugs I found on my phone, although all tests passed at the time:

| What I saw | What it is now |
| --- | --- |
| "Something less spicy" replaced a mild Idli Sambar with a Mysore Masala Dosa of spice level 4 | A swap must be strictly less spicy. If nothing is, Genie says so |
| A late "yes" after an order was answered with "placed successfully". No second order existed, but the sentence was false | Without an open preview, "yes" orders nothing, and Genie says that the order is already placed |
| "Chicken mein koi?" was answered with "no chicken dish in Mumbai", for someone who eats everything | The model had searched for a cuisine called "chicken". A cuisine that does not exist is now searched for as a dish |
| "Under ₹300" was forgotten: after "make it two" the total was ₹544, without a word | Genie says that the total is above the limit, and still asks before it orders |

What I decided, what was generated and how it was checked: [docs/AI_USAGE.md](docs/AI_USAGE.md).
