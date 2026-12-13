"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useScout } from "@/lib/use-scout";
import { meetingLines, movesText } from "@/lib/tree";
import { score } from "@/lib/stats";
import type { Report, TreeNode } from "@/lib/types";
import { Panel } from "@/components/ui/kit";
import { pct, plural } from "@/components/report/parts";

type Colour = "white" | "black";

const meKey = (platform: string) => `skewer:me:${platform}`;
const scoutKey = (platform: string, user: string, tc: string) => `skewer:me-scout:${platform}:${user.toLowerCase()}:${tc}`;

function load(key: string): string {
  try {
    return localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

/**
 * Compares your games with theirs: scouts your own account (same platform and
 * time control), then lists the lines both of you actually reach, with your
 * results and theirs. Your username stays in this browser.
 */
export default function MyRepertoire({ report: r, you, onOpen }: { report: Report; you: Colour; onOpen: (path: TreeNode[]) => void }) {
  const platform = r.player.platform;
  const [username, setUsername] = useState(() => load(meKey(platform)));
  const [scoutId, setScoutId] = useState(() => (username ? load(scoutKey(platform, username, r.timeClass)) : ""));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (platform === "upload") return null;

  const start = async (e: React.FormEvent) => {
    e.preventDefault();
    const u = username.trim();
    if (!u) return;
    setBusy(true);
    setError("");
    try {
      const s = await api.createScout({ platform, username: u, timeClass: r.timeClass, maxGames: 200 });
      try {
        localStorage.setItem(meKey(platform), u);
        localStorage.setItem(scoutKey(platform, u, r.timeClass), s.id);
      } catch { /* storage unavailable: works for this visit only */ }
      setScoutId(s.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start the scout.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel title="Your games against theirs"
      hint={`Scout your own ${platform === "chesscom" ? "Chess.com" : "Lichess"} account to see the lines both of you play. Your username stays in this browser.`}>
      <form onSubmit={start} className="flex flex-wrap gap-2">
        <label htmlFor="me" className="sr-only">Your username</label>
        <input id="me" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="Your username" autoComplete="username" spellCheck={false}
          className="h-9 min-w-40 flex-1 rounded-lg border border-line bg-ink px-3 text-sm outline-none focus:border-mint" />
        <button disabled={busy || !username.trim()} className="h-9 rounded-lg bg-mint px-4 text-sm font-semibold text-on-mint hover:bg-mint-strong disabled:opacity-50">
          {scoutId ? "Refresh" : "Compare"}
        </button>
      </form>
      {error && <p role="alert" className="mt-2 text-sm text-loss">{error}</p>}
      {scoutId && <Comparison key={scoutId} scoutId={scoutId} theirs={r} you={you} onOpen={onOpen} />}
    </Panel>
  );
}

function Comparison({ scoutId, theirs: r, you, onOpen }: { scoutId: string; theirs: Report; you: Colour; onOpen: (path: TreeNode[]) => void }) {
  const state = useScout(scoutId);
  const theirColour: Colour = you === "white" ? "black" : "white";
  if (state.kind === "loading") return <p className="mt-3 text-sm text-muted">Loading your games…</p>;
  if (state.kind === "error") return <p className="mt-3 text-sm text-loss">{state.message}</p>;
  if (state.kind === "progress") {
    return <p className="mt-3 text-sm text-soft">Scouting your games: {Math.round(state.scout.progress * 100)}%{state.scout.message ? ` · ${state.scout.message}` : ""}</p>;
  }
  const mine = state.scout.report?.tree?.[you];
  const theirs = r.tree?.[theirColour];
  if (!mine || !theirs) return <p className="mt-3 text-sm text-muted">One of the reports has no opening tree. Scout again to build it.</p>;
  if (mine.n === 0) return <p className="mt-3 text-sm text-muted">Your report has no games with {you}.</p>;
  const lines = meetingLines(mine, theirs);
  if (lines.length === 0) return <p className="mt-3 text-sm text-muted">Your {you} games and their {theirColour} games share no line of 2+ moves played in 2+ games each.</p>;
  return (
    <ol className="mt-3 flex flex-col gap-2 text-sm">
      {lines.map((l) => {
        const yours = score(l.mine.w, l.mine.d, l.mine.l);
        const them = score(l.theirs.w, l.theirs.d, l.theirs.l);
        return (
          <li key={l.path.map((p) => p.uci).join(" ")}>
            <button onClick={() => onOpen(l.path)} className="w-full rounded-lg bg-raised/60 px-3 py-2 text-left hover:bg-raised">
              <span className="font-semibold">{movesText(l.path.map((p) => p.san!))}</span>
              <span className="tabular mt-0.5 block text-xs text-soft">
                You: {plural(l.mine.n, "game")}, {yours === null ? "–" : pct(yours)} · {r.player.username}: {plural(l.theirs.n, "game")}, {them === null ? "–" : pct(them)}
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}
