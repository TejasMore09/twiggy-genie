"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { stopSound } from "@/lib/speaker";

export const MAX_SECONDS = 60;
const LOOK_EVERY_MS = 100;
/** What browsers can record and the server takes. Safari knows only the second one. */
const FORMATS = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"];

export type MicrophoneProblem = "blocked" | "missing";

/** Nothing here exists on a page without https, or in an old browser. */
export function canRecord(): boolean {
  return Boolean(navigator.mediaDevices?.getUserMedia) && typeof MediaRecorder !== "undefined";
}

type Running = { finish: () => void; cancel: () => void };

/**
 * Records from the microphone for up to a minute. The microphone is on only while `seconds` is a
 * number, and it is let go in every other case, also when the user leaves the page.
 */
export function useRecorder(
  onDone: (sound: Blob) => void,
  onProblem: (problem: MicrophoneProblem) => void,
) {
  const [seconds, setSeconds] = useState<number | null>(null);
  const [level, setLevel] = useState(0);
  const running = useRef<Running | null>(null);
  // The newest ones, because a recording takes longer than a render.
  const listeners = useRef({ onDone, onProblem });
  useEffect(() => {
    listeners.current = { onDone, onProblem };
  });

  const start = useCallback(async () => {
    if (running.current) return;
    let isCancelled = false;
    // While the browser still asks for permission, there is nothing to finish.
    const mine: Running = { finish: () => {}, cancel: () => (isCancelled = true) };
    running.current = mine;
    stopSound();
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (error) {
      if (running.current === mine) running.current = null;
      const isBlocked = error instanceof DOMException && error.name === "NotAllowedError";
      if (!isCancelled) listeners.current.onProblem(isBlocked ? "blocked" : "missing");
      return;
    }
    const release = () => stream.getTracks().forEach((track) => track.stop());
    if (isCancelled) return release();

    const recorder = new MediaRecorder(stream, {
      mimeType: FORMATS.find((format) => MediaRecorder.isTypeSupported(format)),
      audioBitsPerSecond: 32_000,
    });
    const parts: Blob[] = [];
    const meter = listenTo(stream);
    const started = performance.now();
    const timer = setInterval(() => {
      const elapsed = (performance.now() - started) / 1000;
      setLevel(meter.look());
      setSeconds(Math.min(Math.floor(elapsed), MAX_SECONDS));
      if (elapsed >= MAX_SECONDS) mine.finish();
    }, LOOK_EVERY_MS);
    recorder.ondataavailable = ({ data }) => parts.push(data);
    // Also when the microphone is unplugged, or a phone call takes it away.
    recorder.onstop = () => {
      clearInterval(timer);
      meter.close();
      release();
      if (running.current === mine) running.current = null;
      setSeconds(null);
      setLevel(0);
      if (isCancelled) return;
      listeners.current.onDone(new Blob(parts, { type: recorder.mimeType }));
    };
    mine.finish = () => {
      if (recorder.state !== "inactive") recorder.stop();
    };
    mine.cancel = () => {
      isCancelled = true;
      mine.finish();
    };
    recorder.start();
    setSeconds(0);
  }, []);
  const finish = useCallback(() => running.current?.finish(), []);
  const cancel = useCallback(() => {
    running.current?.cancel();
    running.current = null;
  }, []);
  useEffect(() => cancel, [cancel]);
  return { start, finish, cancel, seconds, level };
}

/**
 * How loud it is right now, for the bar next to the time. It decides nothing, because a busy
 * computer or phone can measure silence while somebody speaks.
 */
function listenTo(stream: MediaStream) {
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  const source = context.createMediaStreamSource(stream);
  source.connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  return {
    look: () => {
      analyser.getFloatTimeDomainData(samples);
      return samples.reduce((most, sample) => Math.max(most, Math.abs(sample)), 0);
    },
    close: () => {
      // Naming it here keeps it. A browser may throw away a source that nothing refers to.
      source.disconnect();
      void context.close();
    },
  };
}
