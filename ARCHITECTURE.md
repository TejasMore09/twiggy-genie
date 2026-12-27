# Architecture

How Twiggy Genie is built, and why. The long version, with every rule and screen, is the design document: [docs/DESIGN.md](docs/DESIGN.md). Section numbers such as §5 point there.

## The idea in five lines

- **One set of rules, three doors.** The REST API, the MCP server and Genie call the same services. A food rule is written once, and no door can go around it.
- **The model proposes, code decides.** A language model picks dishes and answers questions. Code decides what may enter a cart, when to ask, and whether an order is placed.
- **An order needs a row in the database, not a promise in a prompt.** Without a valid confirmation there is no order.
- **Text written by restaurants never reaches a model.** So instructions hidden in it have no way in.
- **It has to run on free servers.** This explains the single process, the calculated order status and the health check that does not touch the database.

## Diagram

```mermaid
flowchart LR
  B[Browser] --> W[Next.js on Vercel<br/>passes /api/* on]
  X[Claude, MCP Inspector,<br/>other MCP clients] -- access key --> M
  E[Eval runner] --> R
  E --> C
  W --> R
  W --> C
  subgraph Render["Render: one FastAPI process"]
    R[REST /api/*]
    C[Chat stream /api/chat]
    M[MCP server /mcp<br/>8 tools]
    G[Genie<br/>LangGraph]
    S[Services<br/>catalog, cart, checkout, orders]
    D[Domain rules<br/>pure functions]
    C --> G
    G -- in-process MCP client --> M
    R --> S
    M --> S
    S --> D
  end
  S --> N[(Neon Postgres<br/>row-level security)]
  G --> L[Gemini 3.5 Flash-Lite<br/>Gemini 3.1 Flash-Lite<br/>gpt-oss-120b on Groq]
  C --> V[Voice on Groq<br/>Whisper, Orpheus]
  S --> O[Open-Meteo<br/>weather]
```

| Layer in `backend/app` | Job | Must not |
| --- | --- | --- |
| `domain/` | Food rules, prices, delivery time, order status, cart hash. No input or output | Touch the database, HTTP or a model |
| `services/` | Use cases, each in one transaction | Know about HTTP, MCP or Genie |
| `api/`, `mcp_server/`, `agent/` | The three doors | Contain SQL |

[`test_layers.py`](backend/tests/test_layers.py) checks the imports, so a shortcut between the layers fails in CI.

**Genie uses the real MCP tools.** It opens an MCP client inside the process and calls the same eight tools as Claude does, with the same schemas and errors, but without a network hop. `preview_order` and `place_order` are called by code only and are not in the list that the model gets.

**The browser talks only to Vercel.** Next.js passes `/api/*` on to Render. The session cookie is then first-party and also works in an incognito window.

## Data model

Postgres. Money is stored in paise as an integer, times in UTC.

```mermaid
erDiagram
  users ||--|| profiles : has
  users ||--o{ addresses : has
  users ||--o{ sessions : "logs in with"
  users ||--o{ api_tokens : "connects assistants with"
  users ||--o{ carts : owns
  users ||--o{ chat_sessions : owns
  restaurants ||--o{ dishes : serves
  restaurants ||--o| offers : has
  carts ||--o{ cart_items : contains
  dishes ||--o{ cart_items : "is in"
  carts ||--o{ order_confirmations : "is previewed as"
  order_confirmations ||--o| orders : allows
  orders ||--o{ order_items : contains
  orders ||--o| order_ratings : "is rated by"
  order_items ||--o| dish_ratings : "is rated by"
  chat_sessions ||--o{ chat_messages : contains
  users ||--o{ group_orders : hosts
  group_orders ||--o{ group_members : has
  users ||--o{ group_members : "takes part as"
  group_members ||--o{ group_items : chooses
  group_orders }o--o| carts : "is put into"
```

`llm_calls` stands alone. It holds the cost, time and result of each model call, and no text.

| Rule | How the database keeps it |
| --- | --- |
| Every row belongs to one user | Row-level security on every table with private data. Only the three tables of a group order can be read by others, and only by its members. The app connects as `twiggy_app`, a role that cannot switch it off |
| An item cannot end up in another user's cart or order | Foreign keys that include the `user_id` |
| One active cart per user | Partial unique index |
| One order per confirmation | Unique `orders.confirmation_id` |
| Total = dishes minus offer | Check constraint |
| Orders cannot be changed or deleted by the app | The role may only write the time of a cancellation. Deleting an account goes through one database function |

Passwords are hashed with argon2id. Session cookies and access keys are random 256-bit values, and only their SHA-256 hash is stored.

`users`, `sessions` and `api_tokens` have no row-level security, because they are read before the user is known. Only two files query them (§3).

## How an order is placed

```mermaid
sequenceDiagram
  participant U as User
  participant C as Claude or Genie
  participant S as Checkout service
  participant DB as Postgres
  C->>S: preview_order
  S->>S: food rules, open?, right city?
  S->>DB: save confirmation: user, cart hash, total, 10 minutes
  S-->>C: dishes, total, address, confirmation_id
  C->>U: shows the preview
  U->>C: yes
  C->>S: place_order(confirmation_id)
  S->>S: lock, calculate the hash again, check every rule again
  alt above ₹2,000, above the budget, or an allergen we cannot check
    S-->>C: not placed yet, new confirmation_id
    C->>U: asks again, with the reason
    U->>C: yes
    C->>S: place_order(new confirmation_id)
  end
  S->>DB: insert the order, use up the confirmation, close the cart
  S-->>C: order
```

**The hash covers what the user saw:** dishes, quantities, prices, offer, address, diet and allergens. If any of it changes after the preview, the answer is `CART_CHANGED` and nothing is ordered.

**Why this is code and not a prompt**

- A prompt is a request. Hidden text, a long conversation or a weaker model can override it. A missing row cannot be talked around.
- Claude and other clients bring their own model and prompt. The server controls neither.
- It can be tested. "The model usually asks" is a rate. "No order without a valid confirmation" is a rule.

**What the server cannot prove:** that a person, and not the assistant, said yes in somebody else's app. There we rely on the client's own question before a tool runs. In Genie, only a typed yes or the Confirm button leads to `place_order`.

## Group orders

Friends choose dishes, the host orders them. It is the only place where one user sees rows of another, so the database decides who sees what (migration 0009).

| Who | Reads | Changes |
| --- | --- | --- |
| Stranger, also one who knows the id of the group | Nothing | Nothing |
| Friend | First names, food rules of the group, everybody's dishes | Only their own dishes |
| Host | The same, and the code | Their own dishes, closing and cancelling |

- **One way in.** The app has no right to write into `group_members`. It can only call `join_group(code)`, a database function that checks the code, the time and the number of people. The code has 128 random bits, and a wrong, an expired and a closed one get the same answer.
- **Friends never touch the host's cart.** Their dishes are in `group_items`. When the host closes the group, the host's own request puts them into the cart, checked against the host's rules of that moment. Then it is an ordinary order with a preview and a yes.
- **Two sets of food rules.** A dish has to fit the friend's own rules and the group's, which are those of the host.
- **Closing and choosing wait for each other,** so a dish is either in the cart or its friend is told that the group is closed.

[`test_groups.py`](backend/tests/test_groups.py) tries the same attacks twice: through the services, and in SQL past all of our own checks.

## Guardrails

| Rule | Search | Add to cart | Preview | Place order |
| --- | --- | --- | --- | --- |
| Allergens and diet | Hides the dish | Refuses | Checks again | Checks again |
| Closed restaurant | Hides it | Refuses | Refuses | Refuses |
| Restaurant in another city | Hidden unless asked for | Warns | Refuses | Refuses |
| Limit in the request ("under ₹300") | Filters by price | | Refuses above `max_total` | Total is in the hash |
| Above the budget of the profile | | Warns | Says so | Asks a second time |
| Above ₹2,000 | | Warns | Says so | Asks a second time |

- No tool and no message can loosen diet or allergens. Tools can only add restrictions. An allergy or a diet said in the chat holds until the conversation ends, and is checked again before each preview and order.
- Allergies in ordinary words, such as "peanut butter" or "lactose intolerant", are matched with a table of words. What stays unknown needs a second yes, and every dish card says that it was not checked for it.
- No tool takes an address, so nothing can redirect a delivery.
- **Injected descriptions.** 8 of the 120 restaurants carry instructions for the assistant. Every output uses a sentence built from fields instead ("South Indian restaurant in Bengaluru"). This is an allowlist. A filter would only catch the attacks we already know.
- **Hostile model test.** A fake model adds forbidden dishes, invents confirmation ids and claims that the user agreed. After all 40 sample requests the database has no unsafe dish and no order without a yes.

## How Genie decides to ask or to act

A wrong preview costs the user one sentence, because nothing is ordered yet. So Genie acts when the message has at least one usable signal, such as a dish, a cuisine, a price or a diet, and asks one question when guessing would be arbitrary.

1. **Fast path, no model.** A clear yes or no in English or Hindi. This is the only way to `place_order`.
2. **Interpret, one model call.** The message becomes a typed object: action, dish, limits, quantity. Word lists find allergens and price limits a second time. Either one is enough, and the stricter one counts.
3. **Policy, no model.** Eight rules, checked in order (P1 to P8, §9.2), choose between asking, offering something else and acting. A ninth replaces "not available" in the text of a model with what a search finds.
4. **Shop, one to three model calls.** The model picks among dishes that code has already checked. If it picks none, the best match is taken.
5. **Answer.** Everything about money, orders, status and safety is a fixed sentence filled with facts.

**Language.** Code decides the language of an answer: what the user chose, or else what they wrote in. A fixed table turns Genie's own sentences into Hinglish, so no model translates a price or "nothing is ordered". Whatever a model writes, Devanagari is turned into English letters before it is shown.

The rule number is shown in the tool trace and graded in the evals.

**Three models in a row.** Gemini 3.5 Flash-Lite, then 3.1 Flash-Lite, then gpt-oss-120b on Groq. The client counts requests and tokens and goes to the next model before a limit is reached, or after an error, a timeout or an empty answer. If all fail, the cart, checkout, tracking and MCP still work.

**Privacy.** A prompt never contains the name, email, address or phone number.

## Order status without a worker

An order stores when it was placed, its cooking and travel minutes, and its speed. The status is calculated from these and the clock. A server that slept or restarted is right again at once, and there is no job that could fail. Orders run at 6 times real speed, so a 30-minute delivery takes 5 minutes.

Delivery time = longest cooking time in the cart + distance at 25 km/h.

## Trade-offs

| Decision | Gained | Given up |
| --- | --- | --- |
| One process for REST, MCP and Genie | One deploy, no network between the parts, free | They cannot be scaled separately |
| Rate limits and signals for live pages in memory | No Redis | Only right with a single instance. More would need Redis or `LISTEN/NOTIFY` |
| Access keys instead of OAuth | Simple, can be revoked at once, works in Claude | ChatGPT cannot connect |
| Random tokens instead of JWTs | Logout and revoking work at once | One indexed read per request |
| Exactly eight MCP tools | The required contract, and a short list for the model | Edits are options of `add_to_cart`, not tools with their own names |
| Small, free models | No cost. $0.0007 to $0.0008 per sample request at list price | They misread more, so more is decided in code |
| Word lists next to the model | Allergens, limits and "yes" do not depend on a model | The lists have to be maintained, for each language |
| Fixed sentences for facts | Status and prices are never invented | Genie sounds less free |
| A dish from another city only warns in the cart | The fixed ids of the dataset work for every test user | The refusal comes one step later, at the preview |
| Opening hours are shown, not enforced | The dataset defines "closed" by `is_open` | A place can take an order outside its listed hours |
| Filters instead of vector search | Exact and explainable for 3,000 dishes | No search by meaning. A small table of similar dishes helps |
| Evals graded with facts | The same answer always gets the same grade | Tone and helpfulness are not measured |

**With more users**, the first steps would be a paid instance that does not sleep, limits in Redis so that several instances can run, a paid model quota, and OAuth for assistants.

## Tests

| Kind | What it shows |
| --- | --- |
| Backend tests, about 2,950, on a real Postgres | Rules for all 3,000 dishes, checkout, two users against every route and tool, Genie with scripted models |
| [Contract suite](backend/tests/contract) | The MCP server from outside, judged by the dataset files. It imports none of the app's code, and it also runs against the live site |
| Browser tests, about 600 | Every screen on a phone and a computer, light and dark, with an accessibility check |
| [Evals](backend/evals) | Whole conversations with real models |
| [`check_live.py`](backend/scripts/check_live.py) | A deployment, the way real clients reach it |

CI runs the first three, the linters, strict type checks and a secret scan of the whole history on every push. It needs no secrets.

## Where things are

```
backend/app/domain       food rules, prices, delivery time, status
backend/app/services     cart, checkout, orders, accounts
backend/app/mcp_server   the eight tools and the check of the key
backend/app/agent        Genie: graph, rules, texts, model client
backend/app/api          REST routes, chat stream
backend/migrations       database changes, which only ever add
backend/evals            eval runner, graders, results
web                      Next.js app
data                     the provided dataset, unchanged
```
