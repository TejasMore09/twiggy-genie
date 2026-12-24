const KEY = "twiggy-chat";

/** The open conversation, so that a reloaded page finds it. The server checks whose it is. */
export function rememberedChat(): string | null {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function rememberChat(id: string | null): void {
  try {
    if (id) localStorage.setItem(KEY, id);
    else localStorage.removeItem(KEY);
  } catch {
    // Storage can be switched off. Then a reload starts a new conversation.
  }
}
