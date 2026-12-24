export type SseEvent = { event: string; data: string };

/**
 * Reads server-sent events from a fetch response.
 *
 * The browser's own EventSource only supports GET without a body, and chat needs POST.
 * Network chunks can split anywhere, even inside a line, so text is held back until a
 * blank line completes an event.
 *
 * The server sends a comment every 15 seconds. If nothing at all arrives for `maxSilenceMs`, the
 * connection is dead, even if the browser has not noticed, and this throws.
 */
export async function* readSse(
  body: ReadableStream<Uint8Array>,
  maxSilenceMs = 40_000,
): AsyncGenerator<SseEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await withTimeout(reader.read(), maxSilenceMs);
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      // Hold back a trailing \r: its \n may be at the start of the next chunk.
      const heldBack = buffer.endsWith("\r") ? "\r" : "";
      const blocks = buffer
        .slice(0, buffer.length - heldBack.length)
        .replace(/\r\n?/g, "\n")
        .split("\n\n");
      buffer = blocks.pop()! + heldBack;
      for (const block of blocks) {
        const event = parseBlock(block);
        if (event) yield event;
      }
    }
  } finally {
    // Closes the connection if the caller stops reading early.
    await reader.cancel().catch(() => {});
  }
}

function parseBlock(block: string): SseEvent | null {
  let event = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith(":")) continue; // comment, used as a keepalive
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    const value = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
    if (field === "event") event = value;
    if (field === "data") data.push(value);
  }
  return data.length > 0 ? { event, data: data.join("\n") } : null;
}

async function withTimeout<T>(work: Promise<T>, ms: number): Promise<T> {
  let timer: ReturnType<typeof setTimeout>;
  const tooLate = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error("The connection went silent")), ms);
  });
  return Promise.race([work, tooLate]).finally(() => clearTimeout(timer));
}
