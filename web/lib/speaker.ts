/** Plays Genie's voice. One sound at a time, on the whole page. */

let context: AudioContext | null = null;
let playing: AudioBufferSourceNode | null = null;

/**
 * A browser plays sound only after a tap or a key. The answer comes seconds later, so this is
 * called when the message is sent.
 */
export function prepareSound(): void {
  if (typeof AudioContext === "undefined") return;
  context ??= new AudioContext();
  context.resume().catch(() => {});
}

/** Null if this browser cannot play it. */
export async function readSound(file: ArrayBuffer): Promise<AudioBuffer | null> {
  return (await context?.decodeAudioData(file).catch(() => null)) ?? null;
}

/** False if the browser wants another tap first. `onEnd` also runs when something stops it. */
export function playSound(sound: AudioBuffer, onEnd: () => void): boolean {
  if (context?.state !== "running") return false;
  stopSound();
  playing = context.createBufferSource();
  playing.buffer = sound;
  playing.onended = onEnd;
  playing.connect(context.destination);
  playing.start();
  return true;
}

export function stopSound(): void {
  playing?.stop();
  playing = null;
}
