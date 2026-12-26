"use client";

import { useId, useState } from "react";

import { ErrorText } from "@/components/form";
import { useSession } from "@/components/session";
import { Select } from "@/components/ui/input";
import { ApiError, request, type Account, type ReplyLanguage } from "@/lib/api";
import { rememberedReplyLanguage, rememberReplyLanguage } from "@/lib/reply-language";

const NAMES: Record<ReplyLanguage, string> = {
  match: "Match my message",
  hinglish: "Hinglish",
  english: "English",
};

/** In which language Genie answers. */
export function ReplyIn() {
  const { session } = useSession();
  return session.status === "signed-in" && <Choice account={session.account} />;
}

function Choice({ account }: { account: Account }) {
  const { refresh, logInAgain } = useSession();
  const [chosen, setChosen] = useState(() =>
    account.is_demo ? rememberedReplyLanguage() : account.profile.reply_language,
  );
  const [problem, setProblem] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const id = useId();
  const choose = async (language: ReplyLanguage) => {
    setProblem(null);
    setChosen(language);
    if (account.is_demo) return rememberReplyLanguage(language);
    setIsSaving(true);
    try {
      await request("PUT", "/api/profile/reply-language", { reply_language: language });
      await refresh();
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      if (error.code === "NOT_AUTHENTICATED") return logInAgain();
      setChosen(chosen);
      setProblem(error.message);
    } finally {
      setIsSaving(false);
    }
  };
  return (
    // While someone types on a phone, the little space that is left belongs to the conversation.
    <div className="flex flex-col gap-1 keyboard:hidden">
      <div className="flex items-center gap-2 text-sm">
        <label htmlFor={id} className="shrink-0 text-muted-foreground">
          Reply in
        </label>
        <Select
          id={id}
          value={chosen}
          disabled={isSaving}
          onChange={(event) => void choose(event.target.value as ReplyLanguage)}
          className="w-auto border-transparent bg-transparent px-1 text-sm"
        >
          {Object.entries(NAMES).map(([language, name]) => (
            <option key={language} value={language}>
              {name}
            </option>
          ))}
        </Select>
      </div>
      <div role="alert" className="empty:hidden">
        {problem && <ErrorText>{problem}</ErrorText>}
      </div>
    </div>
  );
}
