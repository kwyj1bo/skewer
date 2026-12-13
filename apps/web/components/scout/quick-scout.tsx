"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { readRecent, type RecentScout } from "@/lib/recent";
import type { TimeClass } from "@/lib/types";
import { Segmented } from "@/components/ui/kit";

const CLASSES: TimeClass[] = ["bullet", "blitz", "rapid", "classical"];

/** The home page's scout form: platform, username, time control, go. */
export function QuickScout() {
  const router = useRouter();
  const [platform, setPlatform] = useState<"lichess" | "chesscom">("lichess");
  const [username, setUsername] = useState("");
  const [timeClass, setTimeClass] = useState<TimeClass>("blitz");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!username.trim()) return;
    setBusy(true);
    setError("");
    try {
      const s = await api.createScout({ platform, username: username.trim(), timeClass, maxGames: 200 });
      router.push(`/scout/${s.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach Skewer. Is the backend running?");
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 rounded-2xl border border-line bg-panel p-4 md:p-5" aria-label="Scout a player">
      <Segmented label="Platform" value={platform} onChange={setPlatform}
        options={[{ value: "lichess", label: "Lichess" }, { value: "chesscom", label: "Chess.com" }]} />
      <div className="flex flex-col gap-2 sm:flex-row">
        <label className="sr-only" htmlFor="qs-user">Opponent&apos;s username</label>
        <input id="qs-user" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="off" spellCheck={false}
          placeholder={platform === "lichess" ? "Opponent's Lichess username" : "Opponent's Chess.com username"}
          className="h-11 min-w-0 flex-1 rounded-lg border border-line bg-ink px-3 text-base outline-none placeholder:text-faint focus:border-mint" />
        <label className="sr-only" htmlFor="qs-tc">Time control</label>
        <select id="qs-tc" value={timeClass} onChange={(e) => setTimeClass(e.target.value as TimeClass)}
          className="h-11 rounded-lg border border-line bg-ink px-3 text-sm capitalize outline-none focus:border-mint">
          {CLASSES.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
        <button disabled={busy || !username.trim()}
          className="h-11 rounded-lg bg-mint px-5 font-bold text-on-mint transition-colors hover:bg-mint-strong disabled:opacity-50">
          {busy ? "Starting…" : "Scout"}
        </button>
      </div>
      <p className="text-xs text-faint">
        Their last 200 {timeClass} games. <Link href="/scout" className="text-mint hover:underline">More options, or upload a PGN file</Link>
      </p>
      {error && <p role="alert" className="rounded-md bg-loss/10 px-3 py-2 text-sm text-loss">{error}</p>}
    </form>
  );
}

/** Reports opened in this browser. */
export function RecentScouts() {
  const [items, setItems] = useState<RecentScout[]>([]);
  // localStorage exists only in the browser: read it after mount.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => setItems(readRecent()), []);
  if (items.length === 0) return null;
  return (
    <section aria-label="Recent scouts">
      <h2 className="mb-2 text-xs uppercase tracking-widest text-muted">Recently opened</h2>
      <ul className="flex flex-wrap gap-2">
        {items.map((s) => (
          <li key={s.id}>
            <Link href={`/scout/${s.id}`} className="block rounded-lg border border-line bg-panel px-3 py-2 text-sm hover:border-mint">
              <span className="font-semibold">{s.username}</span>
              <span className="ml-2 text-xs text-muted">{s.platform === "chesscom" ? "Chess.com" : s.platform === "lichess" ? "Lichess" : "PGN"} · {s.timeClass} · {s.games} games</span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
