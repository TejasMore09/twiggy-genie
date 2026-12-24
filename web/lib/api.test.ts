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
