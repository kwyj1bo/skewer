"use client";

import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import type { ScoutGame } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Empty, Segmented, Skeleton } from "@/components/ui/kit";
import { useTab } from "./workspace";

type Result = "all" | ScoutGame["result"];

export default function GamesList({ scoutId, name }: { scoutId: string; name: string }) {
  const [, , params] = useTab();
  const [games, setGames] = useState<ScoutGame[] | null>(null);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result>("all");
  const [colour, setColour] = useState<"all" | "white" | "black">("all");
  const [q, setQ] = useState("");
  const highlight = Number(params.get("game")) || null;

  useEffect(() => {
    const ctl = new AbortController();
    api.scoutGames(scoutId, ctl.signal).then((r) => setGames(r.games)).catch((e) => {
      if (!ctl.signal.aborted) setError(e instanceof Error ? e.message : "Could not load the games.");
    });
    return () => ctl.abort();
  }, [scoutId]);

  const rows = useMemo(() => (games ?? []).filter((g) =>
    (result === "all" || g.result === result) && (colour === "all" || g.color === colour) &&
    (q === "" || `${g.opening} ${g.opponent} ${g.eco}`.toLowerCase().includes(q.toLowerCase()))), [games, result, colour, q]);

  if (error) return <Empty>{error}</Empty>;
  if (!games) return <div className="flex flex-col gap-2">{Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-10" />)}</div>;
  if (games.length === 0) return <Empty>This report was built before game lists were saved. Start a new scout to list its games.</Empty>;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Result" value={result} onChange={setResult}
          options={[{ value: "all", label: "All" }, { value: "win", label: "Won" }, { value: "draw", label: "Drawn" }, { value: "loss", label: "Lost" }]} />
        <Segmented label="Colour" value={colour} onChange={setColour}
          options={[{ value: "all", label: "Both" }, { value: "white", label: "White" }, { value: "black", label: "Black" }]} />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by opening or opponent" aria-label="Filter games"
          className="h-8 min-w-48 flex-1 rounded-lg border border-line bg-ink px-3 text-sm outline-none focus:border-mint" />
        <span className="tabular text-xs text-muted">{rows.length} of {games.length}</span>
        {rows.length > 0 && <a href={`/api/scouts/${scoutId}/pgn${rows.length < games.length ? `?ids=${rows.slice(0, 500).map((g) => g.id).join(",")}` : ""}`}
          className="rounded-md border border-line px-3 py-1 text-xs font-semibold text-soft hover:text-fg" download>
          {rows.length > 500 ? "PGN (first 500)" : `PGN (${rows.length})`}
        </a>}
      </div>
      <div className="overflow-x-auto rounded-xl border border-line">
        <table className="w-full min-w-[640px] text-sm">
          <thead className="bg-panel text-left text-[11px] uppercase tracking-wider text-muted">
            <tr>
              <th className="px-3 py-2 font-normal">Date</th>
              <th className="px-3 py-2 font-normal">{name}</th>
              <th className="px-3 py-2 font-normal">Opponent</th>
              <th className="px-3 py-2 font-normal">Result</th>
              <th className="px-3 py-2 font-normal">Opening</th>
              <th className="px-3 py-2 text-right font-normal">Moves</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((g) => (
              <tr key={g.id} className={cn("border-t border-line", g.id === highlight && "bg-mint/10")}>
                <td className="tabular whitespace-nowrap px-3 py-2 text-soft">{new Date(g.playedAt).toLocaleDateString()}</td>
                <td className="tabular whitespace-nowrap px-3 py-2"><span className={g.color === "white" ? "text-fg" : "text-muted"}>{g.color === "white" ? "○" : "●"}</span> {g.rating || "–"}</td>
                <td className="whitespace-nowrap px-3 py-2">{g.opponent} <span className="tabular text-xs text-faint">{g.opponentRating || ""}</span></td>
                <td className="px-3 py-2">
                  <span className={cn("font-semibold", g.result === "win" ? "text-win" : g.result === "loss" ? "text-loss" : "text-draw")}>{g.result}</span>
                  <span className="block max-w-[180px] truncate text-xs text-faint" title={g.termination}>{g.termination}</span>
                </td>
                <td className="max-w-[260px] truncate px-3 py-2" title={g.opening}>{g.opening}<span className="ml-1 text-xs text-faint">{g.eco}</span></td>
                <td className="tabular px-3 py-2 text-right">
                  {g.url ? <a href={g.url} target="_blank" rel="noreferrer" className="text-mint hover:underline">{Math.ceil(g.plies / 2)} ↗</a> : Math.ceil(g.plies / 2)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
