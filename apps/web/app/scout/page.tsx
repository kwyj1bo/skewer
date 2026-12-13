"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { TimeClass } from "@/lib/types";

const TIME_CLASSES: TimeClass[] = ["all", "bullet", "blitz", "rapid", "classical", "correspondence"];
const GAME_COUNTS = [50, 100, 200, 300];

export default function ScoutForm() {
  const router = useRouter();
  const [platform, setPlatform] = useState<"lichess" | "chesscom" | "upload">("lichess");
  const [username, setUsername] = useState("");
  const [timeClass, setTimeClass] = useState<TimeClass>("blitz");
  const [maxGames, setMaxGames] = useState(100);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [uploaded, setUploaded] = useState<{ games: number; players: { username: string; games: number }[] } | null>(null);

  const start = async (name = username) => {
    setError("");
    setBusy(true);
    try {
      const s = await api.createScout({ platform, username: name.trim(), timeClass: platform === "upload" ? "all" : timeClass, maxGames });
      router.push(`/scout/${s.id}`);
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "Could not reach Skewer. Is the backend running?";
      setError(msg);
      setBusy(false);
    }
  };

  const onFile = async (f: File | undefined) => {
    if (!f) return;
    setError("");
    setBusy(true);
    try {
      setUploaded(await api.upload(f));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto w-full max-w-[720px] px-6 pb-16 pt-6">
      <p className="eyebrow mb-3">Know who is across the board</p>
      <h1 className="page-title">Build your next game plan.</h1>
      <p className="mt-3 text-sm text-soft">
        Skewer downloads their recent games, checks every position with Stockfish and shows you where they score badly, the mistakes they repeat and how they handle the clock.
      </p>

      <div className="mt-8 flex gap-2">
        {(["lichess", "chesscom", "upload"] as const).map((p) => (
          <button key={p} onClick={() => setPlatform(p)}
            className={`rounded-full px-4 py-2 text-sm font-semibold ${platform === p ? "bg-mint text-on-mint" : "bg-raised hover:bg-line"}`}>
            {p === "lichess" ? "Lichess" : p === "chesscom" ? "Chess.com" : "PGN file"}
          </button>
        ))}
      </div>

      {platform !== "upload" ? (
        <form className="mt-6 flex flex-col gap-5" onSubmit={(e) => { e.preventDefault(); void start(); }}>
          <label className="flex flex-col gap-2 text-sm">
            Username
            <input value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus
              placeholder={platform === "lichess" ? "e.g. DrNykterstein" : "e.g. hikaru"}
              className="rounded-lg border border-line bg-ink px-4 py-3 text-base outline-none focus:border-mint" />
          </label>
          <fieldset className="flex flex-col gap-2 text-sm">
            <legend className="mb-2">Time control</legend>
            <div className="flex flex-wrap gap-2">
              {TIME_CLASSES.map((t) => (
                <Chip key={t} active={timeClass === t} onClick={() => setTimeClass(t)}>{t}</Chip>
              ))}
            </div>
          </fieldset>
          <fieldset className="flex flex-col gap-2 text-sm">
            <legend className="mb-2">Games to analyse</legend>
            <div className="flex flex-wrap gap-2">
              {GAME_COUNTS.map((n) => <Chip key={n} active={maxGames === n} onClick={() => setMaxGames(n)}>{n}</Chip>)}
            </div>
            <span className="text-xs text-faint">Choose the time control closest to your upcoming game. More games give a larger sample, but may include older repertoire choices.</span>
          </fieldset>
          <button disabled={busy || !username.trim()}
            className="mt-2 h-12 rounded-full bg-mint text-lg font-bold text-on-mint transition-colors hover:bg-mint-strong disabled:opacity-50">
            {busy ? "Starting…" : "Scout"}
          </button>
        </form>
      ) : (
        <div className="mt-6 flex flex-col gap-4 text-sm">
          <p className="text-soft">Upload over-the-board or tournament games (up to 5 MB). Then pick the player to scout.</p>
          <input type="file" accept=".pgn,text/plain" onChange={(e) => onFile(e.target.files?.[0])}
            className="rounded-lg border border-dashed border-line bg-ink p-6 file:mr-4 file:rounded-full file:border-0 file:bg-mint file:px-4 file:py-2 file:font-semibold file:text-on-mint" />
          {uploaded && (
            <div>
              <p className="mb-2">{uploaded.games} games read. Who do you want to scout?</p>
              <ul className="flex flex-col gap-1">
                {uploaded.players.slice(0, 12).map((p) => (
                  <li key={p.username}>
                    <button disabled={busy} onClick={() => { setUsername(p.username); void start(p.username); }}
                      className="flex w-full justify-between rounded-md bg-raised px-3 py-2 hover:bg-line">
                      <span>{p.username}</span><span className="text-muted">{p.games} games</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
      {error && <p role="alert" className="mt-4 rounded-md bg-[#3a2326] px-3 py-2 text-sm text-loss">{error}</p>}
    </main>
  );
}

function Chip({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" onClick={onClick}
      className={`rounded-full px-3 py-1.5 capitalize ${active ? "bg-mint text-on-mint" : "bg-raised hover:bg-line"}`}>
      {children}
    </button>
  );
}
