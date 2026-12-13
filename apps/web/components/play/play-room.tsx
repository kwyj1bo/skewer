"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useScout } from "@/lib/use-scout";
import type { PlayingColor } from "@/lib/opponent";
import PrepareEntry from "./prepare-entry";
import SessionSetup from "./session-setup";


export default function PlayRoom() {
  const params = useSearchParams();
  const id = params.get("scout");
  const color = params.get("color") === "black" ? "black" : "white";
  if (id) return <LoadOpponent key={id} id={id} color={color} />;
  return <PrepareEntry />;
}

function LoadOpponent({ id, color }: { id: string; color: PlayingColor }) {
  const state = useScout(id);
  if (state.kind === "error")
    return (
      <main className="page-shell flex flex-col gap-4">
        <h1 className="page-title">Could not prepare this opponent</h1>
        <p role="alert" className="text-loss">
          {state.message}
        </p>
        <Link href="/play" className="text-mint">
          Choose another player
        </Link>
      </main>
    );
  if (state.kind !== "ready") {
    const scout = state.kind === "progress" ? state.scout : null;
    return (
      <main className="page-shell flex max-w-2xl flex-col gap-6 py-20" aria-live="polite">
        <p className="eyebrow">Building your rehearsal</p>
        <h1 className="page-title">Learning their repertoire.</h1>
        <p className="text-soft">{scout?.message || "Loading their games…"}</p>
        <progress
          aria-label="Scouting progress"
          max={100}
          value={scout ? Math.round(scout.progress * 100) : undefined}
          className="h-2 w-full accent-mint"
        />
        <p className="text-sm text-muted">You can leave this page and return. The scout continues in the background.</p>
        <Link href={`/scout/${id}`} className="text-mint">
          Open the scouting report
        </Link>
      </main>
    );
  }
  return <SessionSetup scout={state.scout} report={state.scout.report!} initialColor={color} />;
}
