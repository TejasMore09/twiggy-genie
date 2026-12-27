import assert from "node:assert/strict";
import { mock, test } from "node:test";

import { ApiError, openStream, request } from "./api.ts";
import { serverNow } from "./clock.ts";

function answer(body: string | null, init?: ResponseInit) {
  return mock.method(globalThis, "fetch", async () => new Response(body, init));
}

async function failure(): Promise<ApiError> {
  const error = await request("POST", "/api/x", {}).then(
    () => assert.fail("it did not fail"),
    (error: unknown) => error,
  );
  assert.ok(error instanceof ApiError);
  return error;
}

/** Lets time pass, in small steps, so that everything that waits for an answer goes on. */
async function pass(seconds: number) {
  for (let step = 0; step < seconds * 2; step += 1) {
    mock.timers.tick(500);
    for (let turn = 0; turn < 10; turn += 1) await Promise.resolve();
  }
}

/** Answers with these, one after another, and says what was asked for. */
function answers(...replies: (() => Response)[]): string[] {
  const asked: string[] = [];
  mock.method(globalThis, "fetch", async (path: string, init: RequestInit) => {
    asked.push(`${init.method} ${path}`);
    return (replies.length > 1 ? replies.shift()! : replies[0]!)();
  });
  return asked;
}
const asleep = () => new Response("<h1>Bad gateway</h1>", { status: 502 });
const cutOff = () => {
  throw new TypeError("Load failed");
};
const awake = () => new Response('{"status":"ok"}');

test("before anything is sent, a sleeping server wakes up, and the message goes out once", async () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: Date.now() });
  try {
    const asked = answers(asleep, cutOff, awake);
    const sent = request("POST", "/api/chat", {});
    await pass(10);
    assert.deepEqual(await sent, { status: "ok" });
    const ping = "GET /healthz";
    assert.deepEqual(asked, [ping, ping, ping, "POST /api/chat"]);
    // It is awake now, so nobody asks again. After a long break, somebody does.
    await request("POST", "/api/chat", {});
    assert.equal(asked.length, 5);
    mock.timers.tick(11 * 60_000);
    await request("POST", "/api/chat", {});
    assert.deepEqual(asked.slice(5), [ping, "POST /api/chat"]);
  } finally {
    mock.timers.reset();
  }
});

test("reading is repeated for more than a minute, and then it fails", async () => {
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: Date.now() });
  try {
    const asked = answers(asleep, asleep, cutOff, awake);
    const read = request("GET", "/api/cart");
    await pass(10);
    assert.deepEqual(await read, { status: "ok" });
    assert.equal(asked.length, 4);

    answers(asleep);
    const problems: unknown[] = [];
    request("GET", "/api/cart").catch((error: unknown) => problems.push(error));
    await pass(75);
    assert.equal(problems.length, 0, "the free server can need more than a minute");
    await pass(30);
    assert.ok(problems[0] instanceof ApiError);
    assert.equal(problems[0].code, "NO_ANSWER");
  } finally {
    mock.timers.reset();
  }
});

test("an answer from Twiggy is never asked for twice, and neither is a change", async () => {
  const refused = () => new Response('{"code":"INTERNAL","message":"Oops."}', { status: 500 });
  let asked = answers(refused);
  await assert.rejects(request("GET", "/api/cart"), { code: "INTERNAL" });
  assert.equal(asked.length, 1);
  asked = answers(() => new Response('{"detail":"Not Found"}', { status: 404 }));
  await assert.rejects(request("GET", "/api/cart"), { code: "NO_ANSWER" });
  assert.equal(asked.length, 1);
  asked = answers(asleep);
  await assert.rejects(request("POST", "/api/cart/items", {}), { code: "NO_ANSWER" });
  assert.equal(asked.length, 1);
});

test("without a network, reading goes on when it is back", async () => {
  const online = Object.getOwnPropertyDescriptor(navigator, "onLine");
  const isOnline = (value: boolean) =>
    Object.defineProperty(navigator, "onLine", { value, configurable: true });
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: Date.now() });
  try {
    isOnline(false);
    answers(cutOff);
    await assert.rejects(request("POST", "/api/x", {}), { message: /^You are offline\./ });
    let hasFailed = false;
    const read = request("GET", "/api/cart");
    read.catch(() => (hasFailed = true));
    await pass(300);
    assert.equal(hasFailed, false);
    isOnline(true);
    answers(awake);
    await pass(10);
    assert.deepEqual(await read, { status: "ok" });
    answers(cutOff);
    await assert.rejects(request("POST", "/api/x", {}), { message: /^Twiggy is not answering/ });
  } finally {
    mock.timers.reset();
    if (online) Object.defineProperty(navigator, "onLine", online);
    else Reflect.deleteProperty(navigator, "onLine");
  }
});

test("sends JSON and reads JSON", async () => {
  const fetched = answer('{"total":272}');
  assert.deepEqual(await request("POST", "/api/x", { a: 1 }), { total: 272 });
  const [path, init] = fetched.mock.calls[0]!.arguments as unknown as [string, RequestInit];
  assert.equal(path, "/api/x");
  assert.equal(init.method, "POST");
  assert.equal(init.body, '{"a":1}');
  assert.deepEqual(init.headers, { "Content-Type": "application/json" });
});

test("a reply without content", async () => {
  answer(null, { status: 204 });
  assert.equal(await request("POST", "/api/x"), undefined);
});

test("our own errors keep their code, text and waiting time", async () => {
  answer('{"code":"RATE_LIMITED","message":"Too many requests.","hint":"Try again later."}', {
    status: 429,
    headers: { "Retry-After": "42" },
  });
  const error = await failure();
  assert.equal(error.code, "RATE_LIMITED");
  assert.equal(error.message, "Too many requests. Try again later.");
  assert.equal(error.reason, "Too many requests.");
  assert.equal(error.retryAfterSeconds, 42);
});

for (const [name, body, status] of [
  ["a web page from a proxy", "<h1>Bad gateway</h1>", 502],
  ["a web page with status 200", "<h1>Starting</h1>", 200],
  ["an error that is not ours", '{"detail":"Not Found"}', 404],
] as const) {
  test(name, async () => {
    answer(body, { status });
    assert.equal((await failure()).code, "NO_ANSWER");
  });
}

test("no connection", async () => {
  mock.method(globalThis, "fetch", async () => {
    throw new TypeError("Failed to fetch");
  });
  assert.equal((await failure()).code, "OFFLINE");
});

test("a stream is only a stream if the server says so", async () => {
  const type = { "Content-Type": "text/event-stream; charset=utf-8" };
  answer("data: 1\n\n", { headers: type });
  const text = await new Response(await openStream("/api/chat", {})).text();
  assert.equal(text, "data: 1\n\n");
  answer("<h1>Starting</h1>");
  await assert.rejects(openStream("/api/chat", {}), { code: "NO_ANSWER" });
  answer('{"code":"GENIE_BUSY","message":"Wait.","hint":""}', { status: 409, headers: type });
  await assert.rejects(openStream("/api/chat", {}), { code: "GENIE_BUSY" });
});

test("the clock follows the server, not the phone", async () => {
  const hour = 3_600_000;
  answer("{}", { headers: { Date: new Date(Date.now() + hour).toUTCString() } });
  await request("GET", "/api/x");
  // The header has whole seconds.
  assert.ok(Math.abs(serverNow() - Date.now() - hour) <= 1000);
  answer("{}");
  await request("GET", "/api/x");
  assert.ok(Math.abs(serverNow() - Date.now() - hour) <= 1000, "an answer without a date");
  answer("{}", { headers: { Date: new Date(Date.now() - 2000).toUTCString() } });
  await request("GET", "/api/x");
  assert.ok(Math.abs(serverNow() - Date.now()) <= 5, "a header that is only a moment old");
});
