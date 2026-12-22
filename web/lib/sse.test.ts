import assert from "node:assert/strict";
import { test } from "node:test";

import { readSse, type SseEvent } from "./sse.ts";

const EXPECTED: SseEvent[] = [
  { event: "tick", data: '{"text":"₹272 नमस्ते"}' },
  { event: "message", data: "line one\nline two" },
];

function streamOf(bytes: Uint8Array, chunkSize: number): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(controller) {
      for (let i = 0; i < bytes.length; i += chunkSize) {
        controller.enqueue(bytes.slice(i, i + chunkSize));
      }
      controller.close();
    },
  });
}

async function collect(text: string, chunkSize: number): Promise<SseEvent[]> {
  const events: SseEvent[] = [];
  for await (const event of readSse(streamOf(new TextEncoder().encode(text), chunkSize))) {
    events.push(event);
  }
  return events;
}

for (const newline of ["\n", "\r\n"]) {
  const text = [
    'event: tick\ndata: {"text":"₹272 नमस्ते"}\n\n',
    ": ping\n\n",
    "data: line one\ndata: line two\n\n",
  ]
    .join("")
    .replaceAll("\n", newline);

  test(`parses events at every chunk size, newline ${JSON.stringify(newline)}`, async () => {
    for (let size = 1; size <= text.length; size++) {
      assert.deepEqual(await collect(text, size), EXPECTED, `chunk size ${size}`);
    }
  });
}

test("drops an event that was cut off", async () => {
  assert.deepEqual(await collect("data: whole\n\ndata: cut", 4), [
    { event: "message", data: "whole" },
  ]);
});
