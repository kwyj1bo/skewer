"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect } from "react";
import { rememberScout } from "@/lib/recent";
import { deepState, type Report, type Scout } from "@/lib/types";
import { api } from "@/lib/api";
import { playLink } from "@/lib/opponent";
import { Swords } from "lucide-react";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/kit";
import FollowButton from "@/components/watch/follow-button";
import Overview from "./overview";
import OpeningsLab from "./openings-lab";
import MistakesLab from "./mistakes-lab";
import Training from "./training";
import BattlePlan from "./battle-plan";
import GamesList from "./games-list";

export const TABS = [
  { id: "overview", label: "Overview" },
  { id: "openings", label: "Openings" },
  { id: "mistakes", label: "Mistakes" },
  { id: "training", label: "Training" },
  { id: "plan", label: "Battle plan" },
  { id: "games", label: "Games" },
] as const;
export type TabId = (typeof TABS)[number]["id"];

export const platformName = (p: string) => (p === "chesscom" ? "Chess.com" : p === "lichess" ? "Lichess" : "uploaded games");

/** One URL per view, so a tab (and its selection) can be shared or reloaded. */
export function useTab(): [TabId, (t: TabId, extra?: Record<string, string>) => void, URLSearchParams] {
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const raw = params.get("tab");
  const tab = (TABS.some((t) => t.id === raw) ? raw : "overview") as TabId;
  const go = useCallback((t: TabId, extra?: Record<string, string>) => {
    const q = new URLSearchParams({ tab: t, ...extra });
    router.replace(`${path}?${q}`, { scroll: false });
  }, [path, router]);
  return [tab, go, params];
}

export default function Workspace({ scout, report: r }: { scout: Scout; report: Report }) {
  const [tab, go] = useTab();
  useEffect(() => {
    rememberScout({ id: scout.id, username: r.player.username, platform: r.player.platform, timeClass: r.timeClass, games: r.gamesAnalysed, at: new Date().toISOString() });
  }, [scout.id, r.player.username, r.player.platform, r.timeClass, r.gamesAnalysed]);
  const rating = r.player.ratings?.[r.timeClass];
  const name = r.player.username;
  const coverage = r.playerMoves ? r.scoredMoves! / r.playerMoves : null;
  const puzzles = r.deep?.puzzles.length;
  const deep = deepState(scout);

  return (
    <main className="mx-auto flex w-full max-w-[1250px] flex-col gap-6 workspace-content px-4 pb-20 md:px-12">
      <header className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
        <div>
          <p className="text-xs uppercase tracking-widest text-muted">
            {platformName(r.player.platform)} · {r.timeClass} · {r.gamesAnalysed} games
            {r.from && r.to && <> · {fmtDate(r.from)} – {fmtDate(r.to)}</>}
          </p>
          <h1 className="mt-1 font-[family-name:var(--font-display)] text-3xl font-extrabold tracking-tight md:text-4xl">
            {name}
            {rating ? <span className="ml-3 text-xl font-bold text-muted">{rating}</span> : null}
          </h1>
          <div className="mt-2 flex flex-wrap gap-2">
            {coverage !== null && (
              <Badge tone={coverage >= 0.98 ? "neutral" : "warn"} title={`${r.scoredMoves} of ${r.playerMoves} of their moves have engine scores`}>
                {coverage >= 0.995 ? "every move scored" : `${Math.round(coverage * 100)}% of moves scored`}
              </Badge>
            )}
            {r.deep ? (
              <Badge tone="mint" title={`${r.deep.engine}, depth ${r.deep.depth}`}>
                mistakes re-checked at depth {r.deep.depth}: {r.deep.confirmed} of {r.deep.checked} hold
              </Badge>
            ) : deep === "working" ? (
              <Badge tone="neutral">re-checking mistakes deeper…</Badge>
            ) : deep === "failed" ? (
              <Badge tone="bad">deep check failed</Badge>
            ) : (
              <Badge tone="neutral" title="DEEP_DEPTH is 0 on this server">deep check off</Badge>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-start gap-2 text-sm print:hidden">
          <Link href={playLink(scout.id)} className="primary-action"><Swords size={17} /> Play against {name}</Link>
          {r.player.platform !== "upload" && <FollowButton playerId={r.player.id} timeClass={r.timeClass} />}
          <Link href="/scout" className="rounded-full border border-line px-4 py-2 font-semibold text-soft hover:border-mint hover:text-fg">New scout</Link>
        </div>
      </header>

      <nav role="tablist" aria-label="Report sections" className="print:hidden -mx-4 flex gap-1 overflow-x-auto border-b border-line px-4 md:mx-0 md:px-0">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => go(t.id)}
            className={cn("relative whitespace-nowrap px-3 py-2.5 text-sm font-semibold transition-colors",
              tab === t.id ? "text-fg" : "text-muted hover:text-soft")}>
            {t.label}
            {t.id === "training" && puzzles ? <span className="ml-1.5 text-xs text-mint">{puzzles}</span> : null}
            {tab === t.id && <span className="absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-mint" />}
          </button>
        ))}
      </nav>

      <div role="tabpanel">
        {tab === "overview" && <Overview report={r} scoutId={scout.id} />}
        {tab === "openings" && <OpeningsLab report={r} scoutId={scout.id} />}
        {tab === "mistakes" && <MistakesLab report={r} scoutId={scout.id} />}
        {tab === "training" && <Training report={r} deep={deep} onRetry={() => api.requestDeep(scout.id).then(() => window.location.reload()).catch(() => {})} />}
        {tab === "plan" && <BattlePlan report={r} scoutId={scout.id} />}
        {tab === "games" && <GamesList scoutId={scout.id} name={name} />}
      </div>

      <footer className="border-t border-line pt-4 text-xs leading-relaxed text-faint">
        Report built {new Date(r.generatedAt).toLocaleString()} from the {r.gamesAnalysed} games listed under Games.
        Win, draw and loss counts are from {name}&apos;s side. A mistake cost at least 10 points of win percentage, a blunder 15
        (Lichess&apos;s thresholds: 0.2 and 0.3 on its −1..1 winning-chances scale). Ranges in brackets are 95% intervals;
        grey numbers come from fewer than 10 games.
      </footer>
    </main>
  );
}

export const fmtDate = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
