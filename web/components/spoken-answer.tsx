"use client";

import { Square, Volume2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { requestSound } from "@/lib/api";
import { playSound, prepareSound, readSound, stopSound } from "@/lib/speaker";

/** For this visit. `quiet`: the user pressed Stop. `broken`: there is no voice right now. */
let voice: "on" | "quiet" | "broken" = "on";

/**
 * Reads Genie's newest answer out, for a user who asked by voice. The text is always there, so
 * nothing is lost if it does not work.
 */
export function SpokenAnswer({ sessionId }: { sessionId: string }) {
  const [isOff] = useState(voice === "broken");
  return isOff ? null : <Player sessionId={sessionId} />;
}

function Player({ sessionId }: { sessionId: string }) {
  const [sound, setSound] = useState<AudioBuffer | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [hasFailed, setHasFailed] = useState(false);
  const [isWanted, setIsWanted] = useState(voice === "on");

  useEffect(() => {
    if (!isWanted) return;
    const page = new AbortController();
    const load = async () => {
      const file = await requestSound("/api/voice/speak", { session_id: sessionId }, page.signal);
      const ready = await readSound(file);
      if (page.signal.aborted) return;
      if (!ready) throw new Error("This browser cannot play the sound");
      setSound(ready);
      setIsPlaying(playSound(ready, () => setIsPlaying(false)));
    };
    load().catch(() => {
      if (page.signal.aborted) return;
      voice = "broken";
      setHasFailed(true);
    });
    return () => {
      page.abort();
      stopSound();
    };
  }, [isWanted, sessionId]);

  const listen = () => {
    voice = "on";
    prepareSound();
    if (sound) setIsPlaying(playSound(sound, () => setIsPlaying(false)));
    else setIsWanted(true);
  };
  const stop = () => {
    voice = "quiet";
    stopSound();
  };
  if (hasFailed) {
    return <p className="text-sm text-muted-foreground">Genie can’t read aloud right now.</p>;
  }
  return (
    <Button
      variant="ghost"
      className="-ml-3 self-start px-3 text-muted-foreground"
      disabled={isWanted && !sound}
      focusableWhenDisabled
      onClick={isPlaying ? stop : listen}
    >
      {isPlaying ? <Square aria-hidden /> : <Volume2 aria-hidden />}
      {isPlaying ? "Stop reading" : "Listen"}
    </Button>
  );
}
