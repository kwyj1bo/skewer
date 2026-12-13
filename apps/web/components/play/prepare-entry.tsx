"use client";

import Link from "next/link";
import { ArrowUpRight, Database, BrainCircuit, MessageSquare } from "lucide-react";
import BoardPreview from "./board-preview";
import PlayerSearch from "./player-search";
import { OpponentLibrary } from "./opponent-library";

export default function PrepareEntry() {
  return (
    <main className="page-shell flex flex-col gap-9">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-col gap-2">
          <p className="eyebrow">The preparation room</p>
          <h1 className="page-title">Know the player. Practise the game.</h1>
          <p className="text-sm text-muted">Scout their games, train their model, test your preparation.</p>
        </div>
        <Link href="/scout" className="inline-flex items-center gap-1.5 text-sm text-soft hover:text-mint">
          Just scout a player <ArrowUpRight size={15} />
        </Link>
      </header>
      <div className="preparation-grid">
        <BoardPreview />
        <section className="flex min-w-0 flex-col bg-panel" aria-labelledby="opponent-heading">
          <div className="flex flex-col gap-1.5 border-b border-line px-5 py-4">
            <p className="eyebrow">01 / Choose your opponent</p>
            <h2 id="opponent-heading" className="text-xl font-semibold tracking-tight">Who are you preparing for?</h2>
          </div>
          <div className="p-5"><PlayerSearch /></div>
          <div className="mt-auto flex flex-col gap-4 border-t border-line px-5 py-5">
            {[
              { icon: Database, title: "Their public history", detail: "Finished standard games from the platform you select." },
              { icon: BrainCircuit, title: "Their decisions, learned", detail: "Fine-tune a neural network on their eligible moves." },
              { icon: MessageSquare, title: "Understand the position", detail: "Connect your AI key and ask questions while practising." },
            ].map(({ icon: Icon, title, detail }) => (
              <div key={title} className="flex gap-3">
                <Icon size={17} className="mt-0.5 shrink-0 text-muted" />
                <div className="flex flex-col gap-1"><h3 className="text-sm font-medium">{title}</h3>
                  <p className="text-xs leading-relaxed text-muted">{detail}</p></div>
              </div>
            ))}
          </div>
        </section>
      </div>
      <OpponentLibrary compact />
      <p className="border-t border-line pt-4 text-xs text-muted">Built for preparation before an offline match and review afterwards. Learned tendencies are an approximation of a player’s choices.</p>
    </main>
  );
}
