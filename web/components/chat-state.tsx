"use client";

import { createContext, use, useCallback, useEffect, useRef, useState } from "react";

import { useCart } from "@/components/cart-state";
import { useSession } from "@/components/session";
import { ApiError, openStream, request, type Conversation } from "@/lib/api";
import {
  addEvent,
  NEW_CHAT,
  newTurn,
  readEvent,
  savedTurns,
  updateTurn,
  type Chat,
  type ChatInput,
  type Turn,
} from "@/lib/chat";
import { rememberChat, rememberedChat } from "@/lib/remembered-chat";
import { rememberedReplyLanguage } from "@/lib/reply-language";
import { readSse } from "@/lib/sse";

const NOT_ANSWERED = "This message got no answer. Please try again.";
const TOO_MANY = "That was a lot of messages in a short time. Please wait a moment.";
const FIRST_PAUSE_MS = 1000;
const LONGEST_PAUSE_MS = 8000;

type ChatValue = Chat & {
  /** Null for a conversation that has not begun. */
  sessionId: string | null;
  /** True while an earlier conversation is fetched. */
  isLoading: boolean;
  /** One message at a time. The server insists on it too. */
  isBusy: boolean;
  /** After too many messages: how long to wait. Otherwise 0. */
  secondsBlocked: number;
  /** `byVoice`: the user spoke, so the answer is read out. */
  send: (input: ChatInput, byVoice?: boolean) => void;
  /** Sends a message again that has failed. */
  retry: (turn: Turn) => void;
  startNew: () => void;
};

const ChatContext = createContext<ChatValue | null>(null);

export function useChat(): ChatValue {
  const value = use(ChatContext);
  if (!value) throw new Error("useChat needs a ChatProvider");
  return value;
}

/** Holds the conversation, also while the user looks at another page. */
export function ChatProvider({
  isSignedIn,
  children,
}: {
  isSignedIn: boolean;
  children: React.ReactNode;
}) {
  const { session, logInAgain } = useSession();
  const isDemo = session.status === "signed-in" && session.account.is_demo;
  const cart = useCart();
  const { refresh: refreshCart } = cart;
  const [chat, setChat] = useState<Chat>(NEW_CHAT);
  const [sessionId, setSessionId] = useState(() => (isSignedIn ? rememberedChat() : null));
  const [isLoading, setIsLoading] = useState(sessionId !== null);
  const [isBusy, setIsBusy] = useState(false);
  const [secondsBlocked, setSecondsBlocked] = useState(0);
  // State changes with the next render, and a double tap is faster than that.
  const isSending = useRef(false);
  // Changes with a new conversation, so that an old request can tell that it is out of date.
  const current = useRef(0);

  const forget = useCallback(() => {
    current.current += 1;
    rememberChat(null);
    setSessionId(null);
    setChat(NEW_CHAT);
    setIsLoading(false);
  }, []);

  /**
   * Fetches the conversation from the server until it is complete. `sent` is the message whose
   * answer broke off. Genie finishes a turn even if nobody listens, so asking again is enough,
   * and nothing is ever sent twice.
   */
  const restore = useCallback(
    async (id: string, sent?: Turn) => {
      const started = current.current;
      for (let pause = FIRST_PAUSE_MS; ; pause = Math.min(pause * 2, LONGEST_PAUSE_MS)) {
        try {
          const saved = await request<Conversation>("GET", `/api/chat/${id}`);
          if (current.current !== started) return;
          const turns = savedTurns(saved.messages);
          setIsLoading(false);
          if (!saved.is_answering) {
            const isAnswered = !sent || turns.at(-1)?.said === sent.said;
            if (!isAnswered) turns.push({ ...sent, status: "failed", problem: NOT_ANSWERED });
            setChat({ turns, confirmationId: saved.confirmation_id });
            return;
          }
          const open = sent ?? { ...newTurn("open", { message: "" }), input: null };
          setChat({ turns: [...turns, { ...open, status: "lost" }], confirmationId: null });
          pause = FIRST_PAUSE_MS;
        } catch (error) {
          if (current.current !== started) return;
          if (!(error instanceof ApiError)) throw error;
          if (error.code === "NOT_FOUND") return forget();
          if (error.code === "NOT_AUTHENTICATED") return logInAgain();
        }
        await new Promise((resolve) => setTimeout(resolve, pause));
        if (current.current !== started) return;
      }
    },
    [forget, logInAgain],
  );

  const stream = async (turn: Turn, started: number) => {
    let id = sessionId;
    let isOver = false;
    const change = (update: (turn: Turn) => Turn) => {
      if (current.current === started) setChat((now) => updateTurn(now, turn.id, update));
    };
    try {
      await cart.saved();
      const body = await openStream("/api/chat", {
        ...turn.input,
        session_id: id,
        // For everyone else, the server knows it.
        ...(isDemo && { reply_in: rememberedReplyLanguage() }),
      });
      for await (const message of readSse(body)) {
        const event = readEvent(message);
        if (current.current !== started) return;
        if (event.event === "turn.started") {
          id = event.data.session_id;
          rememberChat(id);
          setSessionId(id);
        }
        if (event.event === "cart.updated") cart.show(event.data.cart);
        isOver ||= event.event === "turn.finished" || event.event === "error";
        change((now) => addEvent(now, event));
        // Not at the end of the connection, which a proxy on the way can keep open for longer.
        if (isOver) break;
      }
      if (!isOver) throw new Error("The stream ended too early");
    } catch (error) {
      if (current.current !== started || isOver) return;
      if (error instanceof ApiError) {
        if (error.code === "NOT_AUTHENTICATED") return logInAgain();
        if (error.code === "RATE_LIMITED") {
          setSecondsBlocked(error.retryAfterSeconds);
          return change((now) => ({ ...now, status: "failed", problem: TOO_MANY }));
        }
        // Without an answer nobody knows whether the message arrived, so the server is asked.
        const isUnknown = error.code === "OFFLINE" || error.code === "NO_ANSWER";
        if (!isUnknown || !id) {
          const problem = isUnknown && navigator.onLine ? NOT_ANSWERED : error.message;
          return change((now) => ({ ...now, status: "failed", problem }));
        }
      }
      change((now) => ({ ...now, status: "lost" }));
      if (id) await restore(id, turn);
    }
  };

  const start = (input: ChatInput, byVoice = false, replaced?: Turn) => {
    if (isSending.current || isLoading || secondsBlocked > 0) return;
    isSending.current = true;
    setIsBusy(true);
    const turn = newTurn(crypto.randomUUID(), input, byVoice);
    setChat((now) => ({ ...now, turns: [...now.turns.filter((old) => old !== replaced), turn] }));
    const started = current.current;
    void stream(turn, started).finally(() => {
      if (current.current !== started) return;
      isSending.current = false;
      setIsBusy(false);
      void refreshCart();
    });
  };

  const startNew = () => {
    forget();
    isSending.current = false;
    setIsBusy(false);
  };

  useEffect(() => {
    if (secondsBlocked <= 0) return;
    const timer = setTimeout(() => setSecondsBlocked(secondsBlocked - 1), 1000);
    return () => clearTimeout(timer);
  }, [secondsBlocked]);

  const [firstId] = useState(sessionId);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the state changes when the server has answered
    if (firstId) void restore(firstId).then(refreshCart);
    // Stops a loop that is still asking for the conversation of a user who has left.
    return () => {
      current.current += 1;
    };
  }, [firstId, restore, refreshCart]);

  const value: ChatValue = {
    ...chat,
    sessionId,
    isLoading,
    isBusy: isBusy || chat.turns.at(-1)?.status === "lost",
    secondsBlocked,
    send: (input, byVoice) => start(input, byVoice),
    retry: (turn) => turn.input && start(turn.input, turn.byVoice, turn),
    startNew,
  };
  return <ChatContext value={value}>{children}</ChatContext>;
}
