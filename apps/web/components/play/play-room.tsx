"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useScout } from "@/lib/use-scout";
import type { PlayingColor } from "@/lib/opponent";
import PlayerSearch from "./player-search";
import SessionSetup from "./session-setup";
import { OpponentLibrary } from "./opponent-library";

export default function PlayRoom() {
  const params = useSearchParams();
  const id = params.get("scout");
  const color = params.get("color") === "black" ? "black" : "white";
  if (id) return <LoadOpponent key={id} id={id} color={color} />;
  return (
    <main className="page-shell flex flex-col gap-12">
      <header className="flex max-w-2xl flex-col gap-4">
        <p className="eyebrow">Rehearsal room</p>
        <h1 className="page-title">
          Your next opponent.
          <br />
          <span className="text-mint">Your next practice game.</span>
        </h1>
        <p className="text-lg leading-relaxed text-soft">
          Play the openings they actually choose. Practise the positions they mishandle. Arrive with a plan you have
          already tested.
        </p>
      </header>
      <div className="grid gap-10 lg:grid-cols-[1fr_0.85fr]">
        <section className="rounded-2xl border border-line bg-panel p-6 md:p-8">
          <h2 className="mb-6 text-xl font-semibold">Who are you preparing for?</h2>
          <PlayerSearch />
        </section>
        <section className="flex flex-col gap-6 py-3">
          <h2 className="text-xl font-semibold">What plays on the other side?</h2>
          {[
            [
              "01",
              "Their actual repertoire",
              "At known positions, replies are sampled from their own games, weighted by how often they played each move.",
            ],
            [
              "02",
              "A model of their decisions",
              "Outside the archive, a personal model uses patterns learned from their games. We show when a general model is standing in.",
            ],
            [
              "03",
              "A rehearsal, with room to explore",
              "Start without hints, then turn on analysis to review. No bot can guarantee what a person will play in your game.",
            ],
          ].map(([n, title, body]) => (
            <div key={n} className="flex gap-4">
              <span className="font-mono text-sm text-mint">{n}</span>
              <div className="flex flex-col gap-2">
                <h3 className="font-semibold">{title}</h3>
                <p className="text-sm leading-relaxed text-muted">{body}</p>
              </div>
            </div>
          ))}
        </section>
      </div>
      <OpponentLibrary compact />
    </main>
  );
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
