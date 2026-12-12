"use client";

import { useState } from "react";
import { linesToPGN, readLines, writeLines, type SavedLine } from "@/lib/saved-lines";
import { movesText } from "@/lib/tree";
import { Panel } from "@/components/ui/kit";

/** "Save this line" with an optional note, for the Openings lab. */
export function SaveLine({ playerId, theirs, ucis, sans }: { playerId: number; theirs: "white" | "black"; ucis: string[]; sans: string[] }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [saved, setSaved] = useState(false);
  if (ucis.length === 0) return null;
  const save = (e: React.FormEvent) => {
    e.preventDefault();
    const rest = readLines(playerId).filter((l) => !(l.theirs === theirs && l.ucis.join(" ") === ucis.join(" ")));
    writeLines(playerId, [{ id: `${Date.now()}`, theirs, ucis, sans, note: note.trim(), at: new Date().toISOString() }, ...rest].slice(0, 50));
    setSaved(true);
    setOpen(false);
  };
  if (saved) return <span className="text-xs text-win">Saved to your Battle plan</span>;
  if (!open) return <button onClick={() => setOpen(true)} className="rounded-md bg-raised px-3 py-1.5 text-sm font-semibold hover:bg-line">Save line</button>;
  return (
    <form onSubmit={save} className="flex w-full gap-2">
      <label htmlFor="line-note" className="sr-only">Note</label>
      <input id="line-note" autoFocus value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} placeholder="Note (optional), e.g. play 3.Bb5+ here"
        className="h-8 min-w-0 flex-1 rounded-md border border-line bg-ink px-2 text-sm outline-none focus:border-mint" />
      <button className="rounded-md bg-mint px-3 text-sm font-semibold text-on-mint hover:bg-mint-strong">Save</button>
    </form>
  );
}

/** The saved lines for one colour, for the Battle plan. */
export function SavedLines({ playerId, opponent, theirs, onOpen }: {
  playerId: number; opponent: string; theirs: "white" | "black"; onOpen: (ucis: string[]) => void;
}) {
  const [all, setAll] = useState<SavedLine[]>(() => readLines(playerId));
  const lines = all.filter((l) => l.theirs === theirs);
  const remove = (id: string) => {
    // Read storage again: another tab may have saved lines since this list loaded.
    const next = readLines(playerId).filter((l) => l.id !== id);
    writeLines(playerId, next);
    setAll(next);
  };
  const download = () => {
    const url = URL.createObjectURL(new Blob([linesToPGN(lines, opponent)], { type: "application/x-chess-pgn" }));
    Object.assign(document.createElement("a"), { href: url, download: `skewer-prep-${opponent}-${theirs}.pgn` }).click();
    URL.revokeObjectURL(url);
  };
  return (
    <Panel title="Your saved lines" hint="Lines you saved in the Openings lab for this colour, kept in this browser."
      aside={lines.length > 0 ? <button onClick={download} className="rounded-md border border-line px-3 py-1 text-xs font-semibold text-soft hover:text-fg print:hidden">PGN</button> : undefined}>
      {lines.length === 0 ? (
        <p className="text-sm text-muted">None yet. In the Openings lab, walk to a position and press Save line.</p>
      ) : (
        <ul className="flex flex-col gap-2 text-sm">
          {lines.map((l) => (
            <li key={l.id} className="flex items-start gap-2 rounded-lg bg-raised/60 px-3 py-2">
              <button onClick={() => onOpen(l.ucis)} className="min-w-0 flex-1 text-left">
                <span className="font-semibold">{movesText(l.sans)}</span>
                {l.note && <span className="mt-0.5 block text-xs text-soft">{l.note}</span>}
              </button>
              <button onClick={() => remove(l.id)} className="text-xs text-muted hover:text-loss print:hidden" aria-label="Delete saved line">Delete</button>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
