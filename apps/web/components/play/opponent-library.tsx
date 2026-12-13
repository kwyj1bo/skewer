"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowRight, Search, Swords } from "lucide-react";
import { readRecent, type RecentScout } from "@/lib/recent";
import { playLink } from "@/lib/opponent";

export function OpponentLibrary({ compact = false }: { compact?: boolean }) {
  const [items, setItems] = useState<RecentScout[]>([]);
  const [query, setQuery] = useState("");
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    const refresh = () => {
      setItems(readRecent());
      setLoaded(true);
    };
    refresh();
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, []);
  const matches = items.filter((s) => s.username.toLowerCase().includes(query.toLowerCase()));
  return (
    <section className="flex flex-col gap-5" aria-label="Your opponents">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-col gap-2">
          <p className="eyebrow">Your preparation desk</p>
          <h2 className="text-2xl font-semibold tracking-tight">
            {compact ? "Pick up where you left off" : "Recently scouted opponents"}
          </h2>
        </div>
        {compact && (
          <Link href="/opponents" className="inline-flex items-center gap-2 text-sm text-mint">
            All opponents <ArrowRight size={15} />
          </Link>
        )}
      </div>
      {!compact && (
        <label className="relative max-w-sm">
          <span className="sr-only">Find an opponent</span>
          <Search size={17} className="absolute left-3 top-3.5 text-muted" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Find a scouted player"
            className="field w-full pl-10"
          />
        </label>
      )}
      {!loaded ? (
        <p aria-busy="true" className="text-muted">
          Loading your recent opponents…
        </p>
      ) : items.length === 0 ? (
        <div className="flex flex-col items-start gap-3 border-y border-line py-8">
          <h3 className="font-semibold">Your next opponent starts here.</h3>
          <p className="max-w-lg text-sm leading-relaxed text-muted">
            Scout a player to keep their report, preparation plan and practice game within reach. Your recent list stays
            in this browser.
          </p>
          <Link href="/scout" className="text-sm font-semibold text-mint">
            Scout your first opponent →
          </Link>
        </div>
      ) : matches.length === 0 ? (
        <p className="py-6 text-muted">No opponents match “{query}”.</p>
      ) : (
        <ul className="divide-y divide-line border-y border-line">
          {matches.slice(0, compact ? 3 : matches.length).map((s) => (
            <li key={s.id} className="flex flex-wrap items-center gap-4 py-5">
              <div
                className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-raised text-lg font-semibold text-mint"
                aria-hidden
              >
                {s.username.slice(0, 1).toUpperCase()}
              </div>
              <div className="min-w-0 flex-1">
                <Link className="block truncate text-lg font-semibold hover:text-mint" href={`/scout/${s.id}`}>
                  {s.username}
                </Link>
                <p className="text-sm text-muted">
                  {s.platform === "chesscom" ? "Chess.com" : s.platform === "upload" ? "PGN archive" : "Lichess"} ·{" "}
                  {s.timeClass} · {s.games} games
                </p>
              </div>
              <div className="flex gap-3">
                <Link href={`/scout/${s.id}?tab=plan`} className="secondary-action">
                  Prepare
                </Link>
                <Link href={playLink(s.id)} className="secondary-action text-mint">
                  <Swords size={16} /> Play
                </Link>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
