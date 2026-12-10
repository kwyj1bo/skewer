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
    <main className="page-rise-in mx-auto w-full max-w-[720px] px-6 pb-16 pt-6">
      <h1 className="font-[family-name:var(--font-display)] text-4xl font-extrabold tracking-tight md:text-5xl">Scout an opponent</h1>
      <p className="mt-3 text-sm text-[#b9cfca]">
        Skewer downloads their recent games, checks every position with Stockfish and shows you where they score badly, the mistakes they repeat and how they handle the clock.
      </p>

      <div className="mt-8 flex gap-2">
        {(["lichess", "chesscom", "upload"] as const).map((p) => (
          <button key={p} onClick={() => setPlatform(p)}
            className={`rounded-full px-4 py-2 text-sm font-semibold ${platform === p ? "bg-[#1dd5a0] text-[#07272e]" : "bg-[#20302f] hover:bg-[#2a3c3b]"}`}>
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
              className="rounded-lg border border-[#2a3c3b] bg-[#111c1d] px-4 py-3 text-base outline-none focus:border-[#1dd5a0]" />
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
            <span className="text-xs text-[#6f918a]">More games give steadier numbers. 100 games take about a minute the first time; later scouts only fetch new games.</span>
          </fieldset>
          <button disabled={busy || !username.trim()}
            className="mt-2 h-12 rounded-full bg-[#1dd5a0] text-lg font-bold text-[#07272e] transition-colors hover:bg-[#17c592] disabled:opacity-50">
            {busy ? "Starting…" : "Scout"}
          </button>
        </form>
      ) : (
        <div className="mt-6 flex flex-col gap-4 text-sm">
          <p className="text-[#b9cfca]">Upload over-the-board or tournament games (up to 5 MB). Then pick the player to scout.</p>
          <input type="file" accept=".pgn,text/plain" onChange={(e) => onFile(e.target.files?.[0])}
            className="rounded-lg border border-dashed border-[#2a3c3b] bg-[#111c1d] p-6 file:mr-4 file:rounded-full file:border-0 file:bg-[#1dd5a0] file:px-4 file:py-2 file:font-semibold file:text-[#07272e]" />
          {uploaded && (
            <div>
              <p className="mb-2">{uploaded.games} games read. Who do you want to scout?</p>
              <ul className="flex flex-col gap-1">
                {uploaded.players.slice(0, 12).map((p) => (
                  <li key={p.username}>
                    <button disabled={busy} onClick={() => { setUsername(p.username); void start(p.username); }}
                      className="flex w-full justify-between rounded-md bg-[#20302f] px-3 py-2 hover:bg-[#2a3c3b]">
                      <span>{p.username}</span><span className="text-[#8fb3aa]">{p.games} games</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
      {error && <p role="alert" className="mt-4 rounded-md bg-[#3a2326] px-3 py-2 text-sm text-[#ffb4b4]">{error}</p>}
    </main>
  );
}

function Chip({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" onClick={onClick}
      className={`rounded-full px-3 py-1.5 capitalize ${active ? "bg-[#1dd5a0] text-[#07272e]" : "bg-[#20302f] hover:bg-[#2a3c3b]"}`}>
      {children}
    </button>
  );
}
