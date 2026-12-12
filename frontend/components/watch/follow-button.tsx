"use client";

import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { api, ApiError } from "@/lib/api";

// Follow a scouted player: the worker re-scouts followed players once a day
// and stores what changed (new openings, score swings) as notifications.
export default function FollowButton({ playerId, timeClass }: { playerId: number; timeClass: string }) {
  const path = usePathname();
  const [state, setState] = useState<"loading" | "anon" | "following" | "not">("loading");
  const [error, setError] = useState("");

  useEffect(() => {
    // Ask who is signed in first: the watchlist answers 401 to visitors,
    // which would put an error in the console on every report.
    api.me()
      .then(({ user }) => {
        if (!user) {
          setState("anon");
          return;
        }
        return api.watchlist().then((r) => setState(r.items.some((it) => it.playerId === playerId) ? "following" : "not"));
      })
      .catch((e) => setState(e instanceof ApiError && e.status === 401 ? "anon" : "not"));
  }, [playerId]);

  const toggle = async () => {
    setError("");
    try {
      if (state === "following") {
        await api.unfollow(playerId);
        setState("not");
      } else {
        await api.follow(playerId, timeClass);
        setState("following");
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    }
  };

  if (state === "loading") return null;
  if (state === "anon") {
    return (
      <a href={`/api/auth/lichess/login?returnTo=${encodeURIComponent(path)}`}
        className="rounded-full border border-line px-4 py-2 font-semibold text-soft hover:border-mint"
        title="Sign in with Lichess to follow this player">
        Follow
      </a>
    );
  }
  return (
    <span className="flex flex-col items-end gap-1">
      <button onClick={toggle} aria-pressed={state === "following"}
        className={state === "following"
          ? "rounded-full border border-mint px-4 py-2 font-semibold text-mint hover:border-loss hover:text-loss"
          : "rounded-full border border-line px-4 py-2 font-semibold text-soft hover:border-mint"}>
        {state === "following" ? "Following" : "Follow"}
      </button>
      {error && <span className="text-xs text-loss">{error}</span>}
    </span>
  );
}
