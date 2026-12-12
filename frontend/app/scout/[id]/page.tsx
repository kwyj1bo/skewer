"use client";

import Link from "next/link";
import { Suspense, use } from "react";
import { useScout } from "@/lib/use-scout";
import Workspace from "@/components/workspace/workspace";
import { Skeleton } from "@/components/ui/kit";

export default function ScoutPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  // Keyed by id: moving to another scout starts from a clean state, so the
  // previous player's report is never shown under the new URL.
  return <ScoutView key={id} id={id} />;
}

function ScoutView({ id }: { id: string }) {
  const state = useScout(id);

  if (state.kind === "error") {
    return (
      <Centered>
        <p className="text-lg text-loss">{state.message}</p>
        <Link href="/scout" className="text-mint hover:underline">Scout another player</Link>
      </Centered>
    );
  }
  if (state.kind === "loading") return <LoadingShell />;
  if (state.kind === "progress") {
    const s = state.scout;
    const pct = Math.round(s.progress * 100);
    return (
      <Centered>
        <p className="text-xs uppercase tracking-widest text-muted">{s.status === "queued" ? "Waiting for a worker" : s.status}</p>
        <div className="h-2 w-72 overflow-hidden rounded-full bg-raised" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
          <div className="h-full bg-mint transition-all duration-500" style={{ width: `${Math.max(3, pct)}%` }} />
        </div>
        <p className="text-soft">{s.message || "Starting…"}</p>
        <p className="max-w-md text-xs text-faint">
          First Skewer downloads the games, then Stockfish scores every position. Positions seen in earlier scouts are not searched again.
        </p>
      </Centered>
    );
  }
  return (
    <Suspense fallback={<LoadingShell />}>
      <Workspace scout={state.scout} report={state.scout.report!} />
    </Suspense>
  );
}

function LoadingShell() {
  return (
    <main className="mx-auto flex w-full max-w-[1250px] flex-col gap-4 px-6 md:px-12" aria-busy>
      <Skeleton className="h-10 w-64" />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-20" />)}
      </div>
      <Skeleton className="h-64" />
    </main>
  );
}

function Centered({ children }: { children: React.ReactNode }) {
  return <main className="flex flex-1 flex-col items-center justify-center gap-4 px-6 py-24 text-center">{children}</main>;
}
