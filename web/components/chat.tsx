"use client";

import { ArrowUp, ArrowUpRight, SquarePen } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState } from "react";

import { CartBar } from "@/components/cart";
import { Comparison, Confirmation, Dishes, Tracking } from "@/components/chat-cards";
import { useChat } from "@/components/chat-state";
import { Steps } from "@/components/chat-steps";
import { ErrorText } from "@/components/form";
import { useIsSlow, Waiting, WAKING_UP } from "@/components/states";
import { Button } from "@/components/ui/button";
import { controlStyle } from "@/components/ui/input";
import type { Account } from "@/lib/api";
import { hasOrdered, last, stepsOf, type Chat as Conversation, type Turn } from "@/lib/chat";
import { cn } from "@/lib/utils";

const MAX_CHARACTERS = 1000;
const STARTERS = [
  "Something light under ₹300",
  "A filling dinner in 30 minutes",
  "Something spicy, please",
];

export function Chat({ account }: { account: Account }) {
  const chat = useChat();
  const { turns, isLoading, isBusy, startNew } = chat;
  const list = useRef<HTMLOListElement>(null);
  useFollow(chat, list);
  useAnswerFocus(turns, list);
  const isNew = turns.length === 0 && !isLoading;
  return (
    <div className="mx-auto flex w-full max-w-2xl min-w-0 flex-1 flex-col px-4 sm:px-6">
      {isNew ? (
        <Welcome name={account.profile.display_name} />
      ) : (
        <>
          <div className="flex items-center justify-between py-2">
            <h1 className="text-xl font-bold">Genie</h1>
            <Button variant="ghost" className="-mr-3 px-3" disabled={isBusy} onClick={startNew}>
              <SquarePen aria-hidden />
              New chat
            </Button>
          </div>
          {isLoading ? (
            <Waiting />
          ) : (
            <ol ref={list} aria-label="Conversation" className="flex flex-col gap-8 pt-2 pb-6">
              {turns.map((turn, index) => (
                <TurnView
                  key={turn.id}
                  turn={turn}
                  later={turns.slice(index + 1)}
                  isLast={index === turns.length - 1}
                />
              ))}
            </ol>
          )}
        </>
      )}
      <Announcer turns={turns} />
      <div className="sticky bottom-(--bottom-bar) mt-auto flex flex-col gap-2 bg-background pt-2 pb-3 short:bottom-0">
        <Composer />
        <CartBar />
      </div>
    </div>
  );
}

function Welcome({ name }: { name: string }) {
  const { send } = useChat();
  return (
    <div className="my-auto flex flex-col gap-8 py-10">
      <div className="flex flex-col gap-2">
        <h1 className="text-4xl font-bold tracking-tight wrap-anywhere">Hello, {name}</h1>
        <p className="text-lg text-muted-foreground">What do you feel like eating?</p>
      </div>
      <ul className="flex flex-col divide-y border-y">
        {STARTERS.map((message) => (
          <li key={message}>
            <button
              type="button"
              onClick={() => send({ message })}
              className="flex min-h-14 w-full items-center justify-between gap-4 text-left font-medium hover:text-primary"
            >
              {message}
              <ArrowUpRight aria-hidden className="size-5 shrink-0 text-primary" />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function TurnView({ turn, later, isLast }: { turn: Turn; later: Turn[]; isLast: boolean }) {
  const { retry, send, isBusy, secondsBlocked } = useChat();
  const comparison = last(turn, "comparison");
  const dishes = last(turn, "dishes");
  const preview = last(turn, "preview")?.preview;
  const order = last(turn, "order.updated")?.order;
  // The same order can come up again. Only the newest card shows it, so no old one is wrong.
  const isNewest = !later.some((next) => last(next, "order.updated")?.order.id === order?.id);
  const chips = isLast && turn.status === "done" ? (last(turn, "suggestions")?.chips ?? []) : [];
  return (
    <li className="flex flex-col gap-4">
      {turn.said && (
        <p className="max-w-[85%] self-end rounded-lg rounded-br-sm bg-primary px-4 py-3 wrap-anywhere whitespace-pre-line text-primary-foreground">
          <span className="sr-only">You: </span>
          {turn.said}
        </p>
      )}
      <div data-answer tabIndex={-1} className="flex flex-col gap-3 outline-none">
        <Steps turn={turn} />
        {turn.text && <p className="wrap-anywhere whitespace-pre-line">{turn.text}</p>}
        {comparison && <Comparison rows={comparison.rows} />}
        {dishes && <Dishes {...dishes} />}
        {preview && (
          <Confirmation
            preview={preview}
            ordered={later.some((next) => hasOrdered(next, preview.confirmation_id))}
          />
        )}
        {order && isNewest && <Tracking order={order} />}
        <Progress turn={turn} />
        {turn.status === "failed" && (
          <div className="flex flex-col items-start gap-3">
            <ErrorText className="text-base">{turn.problem}</ErrorText>
            {isLast && turn.input && (
              <Button
                variant="outline"
                disabled={isBusy || secondsBlocked > 0}
                onClick={() => retry(turn)}
              >
                {secondsBlocked > 0 ? `Try again in ${secondsBlocked} s` : "Try again"}
              </Button>
            )}
          </div>
        )}
        {chips.length > 0 && (
          <ul aria-label="Suggestions" className="flex flex-wrap gap-2">
            {chips.map(({ label, message }) => (
              <li key={label}>
                <Button
                  variant="outline"
                  disabled={isBusy}
                  onClick={() => send({ message })}
                  className="h-auto rounded-full px-4 py-2 whitespace-normal"
                >
                  {label}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </li>
  );
}

function Progress({ turn }: { turn: Turn }) {
  const { status, text } = turn;
  const isSlow = useIsSlow();
  if (status === "lost") {
    return <p role="status">Connecting again. Genie is still working on your answer.</p>;
  }
  // A step that is running already shows that something happens.
  const isThinking = status === "answering" && !text && stepsOf(turn).every((step) => step.result);
  if (status !== "waiting" && !isThinking) return null;
  const isWaking = status === "waiting" && isSlow;
  return (
    <p role="status" className="text-muted-foreground">
      <span className="animate-pulse">{isWaking ? WAKING_UP : "Genie is thinking"}</span>
    </p>
  );
}

function Composer() {
  const { send, isBusy, isLoading, secondsBlocked } = useChat();
  const [text, setText] = useState("");
  const errorId = useId();
  const message = text.trim();
  const tooMany = message.length - MAX_CHARACTERS;
  const canSend = message !== "" && tooMany <= 0 && !isBusy && !isLoading && secondsBlocked === 0;
  const submit = () => {
    if (!canSend) return;
    send({ message });
    setText("");
  };
  return (
    <form
      method="post"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
      className="grid grid-cols-[1fr_auto] items-end gap-2"
    >
      <div id={errorId} role="alert" className="col-span-2 empty:hidden">
        {tooMany > 0 && (
          <ErrorText>That is {tooMany.toLocaleString("en-IN")} characters too long.</ErrorText>
        )}
      </div>
      <textarea
        aria-label="Message to Genie"
        aria-describedby={errorId}
        aria-invalid={tooMany > 0 || undefined}
        placeholder="What would you like to eat?"
        rows={1}
        enterKeyHint="send"
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          // While a Hindi keyboard composes a word, Enter only accepts the word.
          if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
          event.preventDefault();
          submit();
        }}
        className={cn(controlStyle, "field-sizing-content max-h-40 resize-none rounded-lg py-2.5")}
      />
      <Button
        type="submit"
        aria-label="Send"
        disabled={!canSend}
        focusableWhenDisabled
        className="size-11 px-0"
      >
        <ArrowUp aria-hidden />
      </Button>
    </form>
  );
}

/** Reads out each new answer once, when it is complete. An answer that was loaded stays silent. */
function Announcer({ turns }: { turns: Turn[] }) {
  const newest = turns.at(-1);
  const isLive = newest?.input && (newest.status === "done" || newest.status === "failed");
  return (
    <div role="status" className="sr-only">
      {isLive ? newest.problem ?? `Genie: ${newest.text}` : ""}
    </div>
  );
}

const NEAR_THE_END_PX = 160;

/**
 * Keeps the newest message in view, unless the user has scrolled up to read. A long answer shows
 * from its start. A preview shows to its end, because the button is there.
 */
function useFollow({ turns, confirmationId }: Conversation, list: React.RefObject<HTMLElement | null>) {
  const isFollowing = useRef(true);
  const newest = turns.at(-1)?.id;
  useEffect(() => {
    let before = window.scrollY;
    const look = () => {
      const { scrollHeight, clientHeight } = document.documentElement;
      // Only a person scrolls up. This page only ever scrolls down.
      if (window.scrollY < before) isFollowing.current = false;
      if (scrollHeight - clientHeight - window.scrollY < NEAR_THE_END_PX) isFollowing.current = true;
      before = window.scrollY;
    };
    window.addEventListener("scroll", look, { passive: true });
    return () => window.removeEventListener("scroll", look);
  }, []);
  useEffect(() => {
    isFollowing.current = true;
  }, [newest]);
  useEffect(() => {
    const turn = list.current?.lastElementChild;
    if (!turn || !isFollowing.current) return;
    const { scrollHeight, clientHeight } = document.documentElement;
    const end = scrollHeight - clientHeight;
    const start = turn.getBoundingClientRect().top + window.scrollY;
    const top = confirmationId ? end : Math.min(end, start);
    if (top > window.scrollY) window.scrollTo({ top });
  }, [turns, confirmationId, list]);
}

/**
 * The button that sent a message is often gone when the answer comes. The keyboard then goes on
 * from the new answer, and not from the top of the page.
 */
function useAnswerFocus(turns: Turn[], list: React.RefObject<HTMLElement | null>) {
  const newest = turns.at(-1);
  const isAnswered = Boolean(newest?.input) && newest?.status === "done";
  const focusAnswer = useCallback(() => {
    if (document.activeElement !== document.body) return;
    const answers = list.current?.querySelectorAll<HTMLElement>("[data-answer]");
    answers?.[answers.length - 1]?.focus({ preventScroll: true });
  }, [list]);
  useEffect(() => {
    if (isAnswered) focusAnswer();
  }, [isAnswered, newest?.id, focusAnswer]);
}
