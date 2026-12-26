"use client";

import { ArrowUp, Mic, Square } from "lucide-react";
import { useCallback, useId, useRef, useState, useSyncExternalStore } from "react";

import { useChat } from "@/components/chat-state";
import { ErrorText } from "@/components/form";
import { ReplyIn } from "@/components/reply-in";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import { controlStyle } from "@/components/ui/input";
import {
  canRecord,
  MAX_SECONDS,
  useRecorder,
  type MicrophoneProblem,
} from "@/components/use-recorder";
import { ApiError, request, type Transcript } from "@/lib/api";
import { prepareSound } from "@/lib/speaker";
import { cn } from "@/lib/utils";

const MAX_CHARACTERS = 1000;
const PROBLEMS: Record<MicrophoneProblem, string> = {
  blocked: "The microphone is blocked. Allow it in your browser’s settings, or type.",
  missing: "We can’t reach a microphone. You can always type.",
};

/** The message box. What was said is written into it, and only the user sends it. */
export function Composer() {
  const { send, isBusy, isLoading, secondsBlocked } = useChat();
  const [text, setText] = useState("");
  const [isDictated, setIsDictated] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const errorId = useId();
  const addHeard = useCallback((heard: string) => {
    setText((typed) => [typed.trim(), heard].filter(Boolean).join(" "));
    setIsDictated(true);
    box.current?.focus();
  }, []);
  const voice = useVoice(addHeard);
  const message = text.trim();
  const tooMany = message.length - MAX_CHARACTERS;
  const canSend = message !== "" && tooMany <= 0 && !isBusy && !isLoading && secondsBlocked === 0;
  const submit = () => {
    if (!canSend) return;
    if (isDictated) prepareSound();
    send({ message }, isDictated);
    setText("");
    setIsDictated(false);
  };
  return (
    <form
      method="post"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
      className="flex flex-col gap-2"
    >
      <div id={errorId} role="alert" className="empty:hidden">
        {tooMany > 0 && (
          <ErrorText>That is {tooMany.toLocaleString("en-IN")} characters too long.</ErrorText>
        )}
        {voice.problem && <ErrorText>{voice.problem}</ErrorText>}
      </div>
      <VoiceStatus voice={voice} isDictated={isDictated} />
      <div className="flex items-end gap-2">
        <textarea
          ref={box}
          aria-label="Message to Genie"
          aria-describedby={errorId}
          aria-invalid={tooMany > 0 || undefined}
          placeholder="What would you like?"
          rows={1}
          // Nothing saved fits here. Chrome on an iPhone still shows its bar with keys and cards.
          autoComplete="off"
          inputMode="text"
          enterKeyHint="send"
          value={text}
          onChange={(event) => {
            setText(event.target.value);
            // An empty box is a new start.
            if (!event.target.value.trim()) setIsDictated(false);
          }}
          onKeyDown={(event) => {
            // While a Hindi keyboard composes a word, Enter only accepts the word.
            if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
            event.preventDefault();
            submit();
          }}
          className={cn(
            controlStyle,
            "field-sizing-content max-h-40 min-w-0 flex-1 resize-none rounded-lg py-2.5",
          )}
        />
        {voice.isOffered && (
          <Button
            variant={voice.seconds === null ? "outline" : "default"}
            aria-label={voice.seconds === null ? "Speak your message" : "Finish speaking"}
            disabled={voice.isWriting}
            focusableWhenDisabled
            onClick={voice.seconds === null ? voice.start : voice.finish}
            className="size-11 px-0"
          >
            {voice.seconds === null ? <Mic aria-hidden /> : <Square aria-hidden />}
          </Button>
        )}
        <Button
          type="submit"
          aria-label="Send"
          disabled={!canSend}
          focusableWhenDisabled
          className="size-11 px-0"
        >
          <ArrowUp aria-hidden />
        </Button>
      </div>
      <ReplyIn />
    </form>
  );
}

type Voice = ReturnType<typeof useVoice>;

const never = () => () => {};

/** Records, and has the server write down what was said. */
function useVoice(onHeard: (text: string) => void) {
  const { logInAgain } = useSession();
  // The server cannot know, so the button comes with the browser.
  const isPossible = useSyncExternalStore(never, canRecord, () => false);
  const [isUsedUp, setIsUsedUp] = useState(false);
  const [isWriting, setIsWriting] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const write = async (sound: Blob) => {
    setIsWriting(true);
    try {
      onHeard((await request<Transcript>("POST", "/api/voice/transcribe", sound)).text);
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      if (error.code === "NOT_AUTHENTICATED") return logInAgain();
      if (error.code === "VOICE_LIMIT") setIsUsedUp(true);
      setProblem(error.message);
    } finally {
      setIsWriting(false);
    }
  };
  const recorder = useRecorder(write, (kind) => setProblem(PROBLEMS[kind]));
  return {
    ...recorder,
    start: () => {
      setProblem(null);
      void recorder.start();
    },
    isOffered: isPossible && !isUsedUp,
    isWriting,
    problem,
  };
}

function VoiceStatus({ voice, isDictated }: { voice: Voice; isDictated: boolean }) {
  const { seconds, level, isWriting, cancel } = voice;
  const isListening = seconds !== null;
  return (
    <div className="flex flex-col text-sm">
      <div className="flex items-center justify-between gap-3">
        <p role="status" className="font-medium empty:hidden">
          {isListening
            ? "Listening"
            : isWriting
              ? "Writing down what you said"
              : isDictated && "Check the text, then send it."}
        </p>
        {isListening && (
          <div className="flex items-center gap-2">
            <span aria-hidden className="h-2 w-10 overflow-hidden rounded-full bg-muted">
              <span
                className="block h-full origin-left bg-primary"
                style={{ transform: `scaleX(${Math.min(level * 3, 1)})` }}
              />
            </span>
            <span aria-hidden className="tabular-nums">
              {clock(seconds)} / {clock(MAX_SECONDS)}
            </span>
            <Button variant="ghost" className="-mr-3 px-3" onClick={cancel}>
              Cancel
            </Button>
          </div>
        )}
      </div>
      {isListening && (
        <p className="text-muted-foreground">
          Groq turns your voice into text. Twiggy does not keep the recording.
        </p>
      )}
    </div>
  );
}

const clock = (seconds: number) =>
  `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
