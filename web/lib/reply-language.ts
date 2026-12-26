import type { ReplyLanguage } from "@/lib/api";

const KEY = "twiggy-reply-language";

/**
 * The language of Genie's answers for a demo account. Many people share such an account, so each
 * of them keeps this choice in their own browser. Everyone else has it saved with their profile.
 */
export function rememberedReplyLanguage(): ReplyLanguage {
  try {
    const saved = localStorage.getItem(KEY);
    return saved === "hinglish" || saved === "english" ? saved : "match";
  } catch {
    return "match";
  }
}

export function rememberReplyLanguage(language: ReplyLanguage): void {
  try {
    if (language === "match") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, language);
  } catch {
    // Storage can be switched off. Then Genie answers in the language of the message.
  }
}
