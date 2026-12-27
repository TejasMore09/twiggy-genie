"use client";

import { SquarePen } from "lucide-react";
import { useCallback, useEffect, useRef } from "react";

import { CartBar } from "@/components/cart";
import { Comparison, Confirmation, Dishes } from "@/components/chat-cards";
import { useChat } from "@/components/chat-state";
import { Steps } from "@/components/chat-steps";
import { Composer } from "@/components/composer";
import { ErrorText } from "@/components/form";
import { GenieAvatar } from "@/components/logo";
import { Tracking } from "@/components/order";
import { SpokenAnswer } from "@/components/spoken-answer";
import { Dots, useIsSlow, Waiting, WAKING_UP } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Welcome } from "@/components/welcome";
import type { Account } from "@/lib/api";
import {
  aloud,
  last,
  stepsOf,
  whatHappens,
  type Chat as Conversation,
  type Turn,
} from "@/lib/chat";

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
      <div className="sticky bottom-(--bottom-edge) -mx-4 mt-auto flex flex-col gap-2 bg-background px-4 pt-2 pb-3">
        <CartBar />
        <Composer />
      </div>
    </div>
  );
}

function TurnView({ turn, later, isLast }: { turn: Turn; later: Turn[]; isLast: boolean }) {
  const { send, isBusy, sessionId } = useChat();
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
      {/* A line about an old preview starts below Genie's text, and a card takes the whole width. */}
      <div data-answer tabIndex={-1} className="flex flex-col gap-3 outline-none [&>p]:pl-11">
        <div className="flex items-start gap-3">
          <GenieAvatar className="mt-1.5" />
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            <Steps turn={turn} />
            {turn.text && <p className="wrap-anywhere whitespace-pre-line">{turn.text}</p>}
            <Progress turn={turn} />
            {turn.status === "failed" && <Failure turn={turn} isLast={isLast} />}
            {isLast && turn.byVoice && turn.status === "done" && sessionId && (
              <SpokenAnswer sessionId={sessionId} />
            )}
          </div>
        </div>
        {comparison && <Comparison rows={comparison.rows} />}
        {dishes && <Dishes {...dishes} />}
        {preview && <Confirmation preview={preview} />}
        {order && isNewest && <Tracking order={order} />}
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

const STILL_THINKING_AFTER_MS = 6000;

/** Why there is no answer. Only the last message can be sent again. */
export function Failure({ turn, isLast }: { turn: Turn; isLast: boolean }) {
  const { retry, isBusy, secondsBlocked } = useChat();
  return (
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
  );
}

/** What Genie is doing, from the moment the message is sent until the first word of the answer. */
export function Progress({ turn, text: doing }: { turn: Turn; text?: string }) {
  const { status, text } = turn;
  const isSlow = useIsSlow();
  const isVerySlow = useIsSlow(STILL_THINKING_AFTER_MS);
  // A step that is running already shows that something happens.
  const isThinking = status === "answering" && !text && stepsOf(turn).every((step) => step.result);
  if (status !== "waiting" && status !== "lost" && !isThinking) return null;
  // A lost connection is nothing to worry about: Genie goes on, and the answer is fetched later.
  let line = doing ?? whatHappens(turn);
  if (status === "lost" || (isThinking && isVerySlow)) line = "Still thinking…";
  if (status === "waiting" && isSlow) line = WAKING_UP;
  return (
    <p role="status" className="flex min-h-11 items-center gap-2.5 text-muted-foreground">
      <Dots />
      {line}
    </p>
  );
}

/** Reads out each new answer once, when it is complete. An answer that was loaded stays silent. */
export function Announcer({ turns }: { turns: Turn[] }) {
  const newest = turns.at(-1);
  const isLive = newest?.input && (newest.status === "done" || newest.status === "failed");
  return (
    <div role="status" className="sr-only">
      {isLive ? newest.problem ?? `Genie: ${aloud(newest)}` : ""}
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
  const before = useRef(0);
  const newest = turns.at(-1)?.id;
  const look = useCallback(() => {
    const { scrollHeight, clientHeight } = document.documentElement;
    // Only a person scrolls up. This page only ever scrolls down.
    if (window.scrollY < before.current) isFollowing.current = false;
    if (scrollHeight - clientHeight - window.scrollY < NEAR_THE_END_PX) isFollowing.current = true;
    before.current = window.scrollY;
  }, []);
  useEffect(() => {
    before.current = window.scrollY;
    window.addEventListener("scroll", look, { passive: true });
    return () => window.removeEventListener("scroll", look);
  }, [look]);
  useEffect(() => {
    isFollowing.current = true;
    before.current = window.scrollY;
  }, [newest]);
  useEffect(() => {
    // The browser tells of a scroll one frame later, and the answer can be faster than that.
    look();
    const turn = list.current?.lastElementChild;
    if (!turn || !isFollowing.current) return;
    const { scrollHeight, clientHeight } = document.documentElement;
    const end = scrollHeight - clientHeight;
    const start = turn.getBoundingClientRect().top + window.scrollY;
    const top = confirmationId ? end : Math.min(end, start);
    if (top > window.scrollY) window.scrollTo({ top });
    before.current = window.scrollY;
  }, [turns, confirmationId, list, look]);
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
