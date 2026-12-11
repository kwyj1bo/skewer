"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { WatchItem } from "@/lib/types";

const platformName = (p: string) => (p === "chesscom" ? "Chess.com" : "Lichess");

export default function WatchlistPage() {
  const [items, setItems] = useState<WatchItem[] | null>(null);
  const [anon, setAnon] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api.watchlist().then((r) => setItems(r.items)).catch((e) => {
      if (e instanceof ApiError && e.status === 401) setAnon(true);
      else setError(e.message);
    });
  }, []);

  const unfollow = async (id: number) => {
    await api.unfollow(id).catch(() => {});
    setItems((xs) => xs?.filter((x) => x.playerId !== id) ?? null);
  };
  const markRead = async (id: number) => {
    await api.markRead(id).catch(() => {});
    setItems((xs) => xs?.map((x) => (x.playerId === id ? { ...x, unread: 0 } : x)) ?? null);
  };

  return (
    <main className="page-rise-in mx-auto flex w-full max-w-[900px] flex-col gap-6 px-6 pb-20 md:px-12">
      <div>
        <h1 className="font-[family-name:var(--font-display)] text-4xl font-extrabold tracking-tight">Watchlist</h1>
        <p className="mt-1 text-sm text-[#8fb3aa]">Players you follow are re-scouted once a day. New openings and score changes show up here.</p>
      </div>
      {anon && (
        <p className="text-[#cfe0dc]">
          <a href="/api/auth/lichess/login?returnTo=%2Fwatchlist" className="text-[#1dd5a0]">Sign in with Lichess</a> to follow players.
        </p>
      )}
      {error && <p className="text-[#ffb4b4]">{error}</p>}
      {items && items.length === 0 && (
        <p className="text-[#cfe0dc]">
          You follow nobody yet. <Link href="/scout" className="text-[#1dd5a0]">Scout a player</Link> and press Follow on the report.
        </p>
      )}
      <ul className="flex flex-col gap-3">
        {items?.map((it) => (
          <li key={it.playerId} className="flex flex-col gap-2 rounded-xl bg-[#1d2d2e] px-5 py-4">
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-baseline gap-3">
                <span className="font-[family-name:var(--font-display)] text-xl font-extrabold">{it.username}</span>
                <span className="text-xs uppercase tracking-widest text-[#8fb3aa]">{platformName(it.platform)} · {it.timeClass}</span>
                {it.unread > 0 && <span className="rounded-full bg-[#1dd5a0] px-2 text-xs font-semibold text-[#07272e]">{it.unread} new</span>}
              </div>
              <div className="flex gap-3 text-sm">
                {it.latestScoutId && <Link href={`/scout/${it.latestScoutId}`} className="text-[#1dd5a0] hover:underline">Latest report</Link>}
                {it.unread > 0 && <button onClick={() => markRead(it.playerId)} className="text-[#8fb3aa] hover:text-[#e9f3f0]">Mark read</button>}
                <button onClick={() => unfollow(it.playerId)} className="text-[#8fb3aa] hover:text-[#ffb4b4]">Unfollow</button>
              </div>
            </div>
            {it.lastChanges && it.lastChanges.length > 0 ? (
              <div>
                <p className="text-xs text-[#8fb3aa]">Changes {it.lastChangedAt ? `on ${new Date(it.lastChangedAt).toLocaleDateString()}` : ""}</p>
                <ul className="mt-1 flex flex-col gap-1 text-sm">
                  {it.lastChanges.map((c, i) => <li key={i} className="flex gap-2"><span className="text-[#1dd5a0]">▸</span>{c.text}</li>)}
                </ul>
              </div>
            ) : (
              <p className="text-sm text-[#8fb3aa]">No changes yet. Following since {new Date(it.since).toLocaleDateString()}.</p>
            )}
          </li>
        ))}
      </ul>
    </main>
  );
}
