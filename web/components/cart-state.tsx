"use client";

import { createContext, use, useCallback, useEffect, useRef, useState } from "react";

import { useSession } from "@/components/session";
import { ApiError, request, type Cart, type CartChange, type CartLine } from "@/lib/api";
import { cartNews } from "@/lib/cart-news";

/** The last change, for a short note. A new id means a new change, also with the same words. */
export type News = { id: number; text: string };

type CartValue = {
  /** Null until it has been loaded. */
  cart: Cart | null;
  /** The dishes in it, without one that is just being taken out. */
  lines: CartLine[];
  news: News | null;
  /** What went wrong with the last change or while loading. */
  problem: string | null;
  isSaving: boolean;
  /** How many of a dish the cart holds, counting taps that are still being saved. */
  quantityOf: (dishId: string) => number;
  /** Sets the exact number. 0 takes the dish out. */
  setQuantity: (dishId: string, quantity: number) => void;
  /** Puts a new dish into the cart. Returns the problem, if there is one. */
  add: (dishId: string, replaceCart?: boolean, quantity?: number) => Promise<ApiError | null>;
  /** Uses an offer, or none. Returns the problem, if there is one. */
  chooseOffer: (code: string | null) => Promise<ApiError | null>;
  /** Shows a cart that came with an event of the chat. */
  show: (cart: Cart) => void;
  refresh: () => Promise<void>;
  /** Resolves when every tap has been saved, so that Genie sees the same cart as the user. */
  saved: () => Promise<void>;
};

const CartContext = createContext<CartValue | null>(null);

export function useCart(): CartValue {
  const value = use(CartContext);
  if (!value) throw new Error("useCart needs a CartProvider");
  return value;
}

export function CartProvider({
  isSignedIn,
  children,
}: {
  isSignedIn: boolean;
  children: React.ReactNode;
}) {
  const { logInAgain } = useSession();
  const [cart, setCart] = useState<Cart | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // Taps that the server has not confirmed yet, as dish id to quantity.
  const [wanted, setWanted] = useState<ReadonlyMap<string, number>>(new Map());
  const waiting = useRef(new Map<string, number>());
  const saving = useRef<Promise<void> | null>(null);
  // Answers can overtake each other. An older one never replaces a newer one.
  const requests = useRef({ sent: 0, shown: 0 });
  const [news, setNews] = useState<News | null>(null);
  const shownCart = useRef<Cart | null>(null);

  const showCart = useCallback((shown: Cart) => {
    const text = shownCart.current && cartNews(shownCart.current, shown);
    shownCart.current = shown;
    setCart(shown);
    if (text) setNews((before) => ({ id: (before?.id ?? 0) + 1, text }));
  }, []);

  const load = useCallback(
    async (answer: () => Promise<Cart>): Promise<ApiError | null> => {
      const number = ++requests.current.sent;
      try {
        const loaded = await answer();
        if (number > requests.current.shown) {
          requests.current.shown = number;
          showCart(loaded);
        }
        setProblem(null);
        return null;
      } catch (error) {
        if (!(error instanceof ApiError)) throw error;
        if (error.code === "NOT_AUTHENTICATED") await logInAgain();
        return error;
      }
    },
    [logInAgain, showCart],
  );

  const refresh = useCallback(async () => {
    const error = await load(() => request<Cart>("GET", "/api/cart"));
    if (error) setProblem(error.reason);
  }, [load]);

  const change = useCallback(
    (data: Partial<CartChange> & { dish_id: string }) =>
      load(() => request<Cart>("POST", "/api/cart/items", data)),
    [load],
  );

  const saveTaps = useCallback(async () => {
    for (const taps = waiting.current; taps.size > 0; ) {
      const [dishId, quantity] = taps.entries().next().value!;
      const error = await change({ dish_id: dishId, quantity, mode: "set" });
      // Tapped again in the meantime: the newer number is sent next.
      if (!error && taps.get(dishId) !== quantity) continue;
      taps.delete(dishId);
      setWanted(new Map(taps));
      if (error) {
        await refresh();
        setProblem(error.reason);
      }
    }
    saving.current = null;
  }, [change, refresh]);

  const setQuantity = useCallback(
    (dishId: string, quantity: number) => {
      waiting.current.set(dishId, quantity);
      setWanted(new Map(waiting.current));
      saving.current ??= saveTaps();
    },
    [saveTaps],
  );

  useEffect(() => {
    if (!isSignedIn) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the state changes when the server has answered
    void refresh();
    // An assistant such as Claude may have changed the same cart while this page was hidden.
    const lookAgain = () => document.visibilityState === "visible" && void refresh();
    document.addEventListener("visibilitychange", lookAgain);
    window.addEventListener("online", lookAgain);
    return () => {
      document.removeEventListener("visibilitychange", lookAgain);
      window.removeEventListener("online", lookAgain);
    };
  }, [isSignedIn, refresh]);

  const saved = async () => {
    while (saving.current) await saving.current;
  };
  const quantityOf = (dishId: string) =>
    wanted.get(dishId) ?? cart?.items.find(({ dish_id }) => dish_id === dishId)?.quantity ?? 0;

  const value: CartValue = {
    cart,
    lines: cart?.items.filter(({ dish_id }) => quantityOf(dish_id) > 0) ?? [],
    news,
    problem,
    isSaving: wanted.size > 0,
    quantityOf,
    setQuantity,
    add: (dishId, replaceCart = false, quantity = 1) =>
      change({ dish_id: dishId, replace_cart: replaceCart, quantity }),
    chooseOffer: async (code) => {
      // The offer may need the dish that was tapped a moment ago.
      await saved();
      return load(() => request<Cart>("PUT", "/api/cart/offer", { code }));
    },
    show: (shown) => {
      requests.current.shown = ++requests.current.sent;
      showCart(shown);
    },
    refresh,
    saved,
  };
  return <CartContext value={value}>{children}</CartContext>;
}
