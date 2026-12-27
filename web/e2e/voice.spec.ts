/**
 * Speaking to Genie, and Genie reading its answer out. Chrome plays a microphone that beeps, and
 * the test plays what Groq would write or say.
 */
import { expect, test, type Page } from "@playwright/test";

import {
  ACCOUNT,
  answer,
  CART,
  CHAT_PATH,
  playApi,
  problem,
  returning,
  SIGNED_OUT,
  sessionEndsAt,
  type TurnName,
} from "./api.ts";

const HEAR = "POST /api/voice/transcribe";
const SPEAK = "POST /api/voice/speak";
const SAID = "Teen sau ke andar masala dosa";
const session_id = CHAT_PATH.replace("/api/chat/", "");

test.use({
  permissions: ["microphone"],
  launchOptions: {
    args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
  },
});

type Changes = NonNullable<Parameters<typeof playApi>[1]>;

/** Silence as a WAV file, because only its length matters here. */
function sound(seconds: number): Buffer {
  const rate = 8000;
  const data = Buffer.alloc(seconds * rate * 2);
  const head = Buffer.alloc(44);
  head.write("RIFF", 0);
  head.writeUInt32LE(36 + data.length, 4);
  head.write("WAVEfmt ", 8);
  head.writeUInt32LE(16, 16);
  head.writeUInt16LE(1, 20);
  head.writeUInt16LE(1, 22);
  head.writeUInt32LE(rate, 24);
  head.writeUInt32LE(rate * 2, 28);
  head.writeUInt16LE(2, 32);
  head.writeUInt16LE(16, 34);
  head.write("data", 36);
  head.writeUInt32LE(data.length, 40);
  return Buffer.concat([head, data]);
}
const speech = (seconds = 30) => ({
  body: sound(seconds),
  headers: { "Content-Type": "audio/wav" },
});

async function open(page: Page, changes: Changes = {}, answers: TurnName[] = ["preview"]) {
  await returning(page);
  // Remembers every microphone that was opened, to see that it is let go.
  await page.addInitScript(() => {
    const tracks: MediaStreamTrack[] = [];
    Object.assign(window, { tracks });
    const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (wanted) => {
      const stream = await real(wanted);
      tracks.push(...stream.getTracks());
      return stream;
    };
  });
  const api = await playApi(page, {
    "GET /api/me": { body: ACCOUNT },
    "GET /api/cart": { body: CART },
    "POST /api/chat": () => answer(answers.shift()!),
    [HEAR]: { body: { text: SAID } },
    [SPEAK]: speech(),
    ...changes,
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Hello, Asha" })).toBeVisible();
  const count = (name: string) => api.calls.filter((call) => call.name === name).length;
  return { ...api, count };
}

const microphones = (page: Page) =>
  page.evaluate(() =>
    (window as unknown as { tracks: MediaStreamTrack[] }).tracks.map((track) => track.readyState),
  );
const box = (page: Page) => page.getByLabel("Message to Genie");
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

async function speak(page: Page) {
  await button(page, "Speak your message").click();
  await expect(page.getByText("Listening")).toBeVisible();
  // The microphone beeps once a second.
  await expect(page.getByText(/^0:0[2-9] \/ 1:00$/)).toBeVisible();
  await button(page, "Finish speaking").click();
}

async function ask(page: Page) {
  await speak(page);
  await expect(box(page)).toHaveValue(SAID);
  await button(page, "Send").click();
  // The last of them, because the test plays the same order again.
  await expect(page.getByRole("button", { name: /^Confirm/ }).last()).toBeVisible();
}

test.describe("with a microphone", () => {
  test("what was said waits in the box until the user sends it", async ({ page }) => {
    const { calls, count } = await open(page);
    await box(page).fill("Please:");
    await button(page, "Speak your message").click();
    await expect(page.getByText("Twiggy does not keep the recording")).toBeVisible();
    expect(await microphones(page)).toEqual(["live"]);
    await expect(page.getByText(/^0:0[2-9] \/ 1:00$/)).toBeVisible();
    await button(page, "Finish speaking").click();

    await expect(box(page)).toHaveValue(`Please: ${SAID}`);
    await expect(box(page)).toBeFocused();
    await expect(page.getByText("Check the text, then send it.")).toBeVisible();
    expect(await microphones(page)).toEqual(["ended"]);
    const recording = calls.find((call) => call.name === HEAR)!.body as Buffer;
    expect(recording.length).toBeGreaterThan(1000);
    expect(count("POST /api/chat")).toBe(0);

    await page.keyboard.press("Enter");
    await expect(page.getByText(`You: Please: ${SAID}`, { exact: true })).toBeVisible();
    // Only the text is sent, as if it had been typed.
    expect(calls.find((call) => call.name === "POST /api/chat")!.body).toEqual({
      message: `Please: ${SAID}`,
      session_id: null,
    });
  });

  test("the answer is read out, and Stop keeps Genie quiet", async ({ page }) => {
    const { calls, count } = await open(page, {}, ["preview", "preview", "preview", "preview"]);
    await ask(page);
    await expect(button(page, "Stop reading")).toBeVisible();
    expect(calls.find((call) => call.name === SPEAK)!.body).toEqual({ session_id });
    await button(page, "Stop reading").click();
    await expect(button(page, "Listen")).toBeEnabled();

    // The sound is already here, so it is not asked for again.
    await button(page, "Listen").click();
    await expect(button(page, "Stop reading")).toBeVisible();
    expect(count(SPEAK)).toBe(1);
    await button(page, "Stop reading").click();

    // Still quiet for the next answer, until the user wants to listen.
    await ask(page);
    await expect(button(page, "Listen")).toHaveCount(1);
    await expect(button(page, "Listen")).toBeEnabled();
    expect(count(SPEAK)).toBe(1);
    await button(page, "Listen").click();
    await expect(button(page, "Stop reading")).toBeVisible();
    expect(count(SPEAK)).toBe(2);

    // A typed message gets a silent answer, and the old one stops.
    await box(page).fill("show my cart");
    await button(page, "Send").click();
    await expect(page.getByText("You: show my cart", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: /^Confirm/ })).toHaveCount(3);
    await expect(button(page, "Stop reading")).toHaveCount(0);
    await expect(button(page, "Listen")).toHaveCount(0);
    expect(count(SPEAK)).toBe(2);
  });

  test("after the last word there is a Listen button", async ({ page }) => {
    await open(page, { [SPEAK]: speech(1) });
    await ask(page);
    await expect(button(page, "Listen")).toBeEnabled();
  });

  test("starting to speak stops Genie", async ({ page }) => {
    await open(page);
    await ask(page);
    await expect(button(page, "Stop reading")).toBeVisible();
    await button(page, "Speak your message").click();
    await expect(button(page, "Listen")).toBeVisible();
  });

  test("without Genie's voice everything else works", async ({ page }) => {
    const { count } = await open(
      page,
      { [SPEAK]: problem(503, "VOICE_UNAVAILABLE", "Voice is not available right now.") },
      ["preview", "preview"],
    );
    await ask(page);
    await expect(page.getByText("Genie can’t read aloud right now.")).toBeVisible();
    // It says so once, and does not try again.
    await ask(page);
    await expect(page.getByText("Genie can’t read aloud right now.")).toHaveCount(0);
    expect(count(SPEAK)).toBe(1);
  });

  test("cancel throws the recording away", async ({ page }) => {
    const { count } = await open(page);
    await button(page, "Speak your message").click();
    await expect(page.getByText(/^0:0[2-9] \/ 1:00$/)).toBeVisible();
    await button(page, "Cancel").click();
    await expect(page.getByText("Listening")).toHaveCount(0);
    expect(await microphones(page)).toEqual(["ended"]);
    await expect(box(page)).toHaveValue("");
    expect(count(HEAR)).toBe(0);
    await speak(page);
    await expect(box(page)).toHaveValue(SAID);
  });

  test("leaving the page lets the microphone go", async ({ page }) => {
    const { count } = await open(page);
    await button(page, "Speak your message").click();
    await expect(page.getByText("Listening")).toBeVisible();
    await page.getByRole("link", { name: "Explore" }).first().click();
    await expect(page.getByRole("heading", { level: 1, name: "Explore" })).toBeVisible();
    await expect.poll(() => microphones(page)).toEqual(["ended"]);
    expect(count(HEAR)).toBe(0);
  });

  test("a minute is the end", async ({ page }) => {
    await page.clock.install();
    const { count } = await open(page);
    await button(page, "Speak your message").click();
    await expect(page.getByText("Listening")).toBeVisible();
    await page.clock.runFor(2000);
    // Long enough for a beep, which does not follow the clock of the page.
    await expect(async () => {
      await page.clock.runFor(100);
      await expect(page.locator('[style*="scaleX(1)"]')).toBeVisible({ timeout: 50 });
    }).toPass();
    expect(count(HEAR)).toBe(0);
    await page.clock.fastForward(60_000);
    await expect(box(page)).toHaveValue(SAID);
    expect(await microphones(page)).toEqual(["ended"]);
  });

  test("a recording that measures as silent is sent like any other", async ({ page }) => {
    await open(page);
    // A busy phone can measure silence while somebody speaks, so this must never stop the user.
    await page.evaluate(() => {
      navigator.mediaDevices.getUserMedia = async () =>
        new AudioContext().createMediaStreamDestination().stream;
    });
    await speak(page);
    await expect(box(page)).toHaveValue(SAID);
    await expect(page.getByText("Check the text, then send it.")).toBeVisible();
  });

  test("at the limit of the day the button goes away", async ({ page }) => {
    const limit = "You have used your voice requests for today.";
    await open(page, { [HEAR]: problem(429, "VOICE_LIMIT", limit, "You can always type.") });
    await speak(page);
    await expect(page.getByText(limit)).toBeVisible();
    await expect(button(page, "Speak your message")).toHaveCount(0);
    await box(page).fill("idli");
    await expect(button(page, "Send")).toBeEnabled();
  });

  test("after a failure it can be tried again", async ({ page }) => {
    const { handlers } = await open(page, {
      [HEAR]: problem(422, "NOTHING_HEARD", "Didn't catch that. Try again, or type."),
    });
    await box(page).fill("idli");
    await speak(page);
    await expect(page.getByText("Didn't catch that.")).toBeVisible();
    await expect(box(page)).toHaveValue("idli");
    handlers[HEAR] = { body: { text: "sambar" } };
    await speak(page);
    await expect(page.getByText("Didn't catch that.")).toHaveCount(0);
    await expect(box(page)).toHaveValue("idli sambar");
  });

  test("a session that ended leads to the login", async ({ page }) => {
    await open(page, sessionEndsAt(HEAR));
    await speak(page);
    await expect(page.getByRole("button", { name: "Log in", exact: true })).toBeVisible();
    expect(SIGNED_OUT.status).toBe(401);
  });
});

test.describe("without a microphone", () => {
  test("a blocked one says what to do", async ({ page }) => {
    await open(page);
    await page.evaluate(() => {
      navigator.mediaDevices.getUserMedia = () =>
        Promise.reject(new DOMException("no", "NotAllowedError"));
    });
    await button(page, "Speak your message").click();
    await expect(page.getByText("The microphone is blocked.")).toBeVisible();
    await expect(button(page, "Speak your message")).toBeEnabled();
  });

  test("a computer that has none says so", async ({ page }) => {
    await open(page);
    await page.evaluate(() => {
      navigator.mediaDevices.getUserMedia = () =>
        Promise.reject(new DOMException("no", "NotFoundError"));
    });
    await button(page, "Speak your message").click();
    await expect(page.getByText("We can’t reach a microphone.")).toBeVisible();
  });

  test("an old browser gets no button", async ({ page }) => {
    await page.addInitScript(() => Reflect.deleteProperty(window, "MediaRecorder"));
    await open(page);
    await expect(box(page)).toBeVisible();
    await expect(button(page, "Speak your message")).toHaveCount(0);
  });
});
