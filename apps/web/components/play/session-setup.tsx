"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ArrowLeft, ArrowRight, BookOpen, Swords } from "lucide-react";
import { api } from "@/lib/api";
import { botReadiness, opponentColor, rehearsalPositions, START_POSITION, type PlayingColor } from "@/lib/opponent";
import { rememberScout } from "@/lib/recent";
import type { BotInfo, Report, Scout } from "@/lib/types";
import PlayBoard from "@/components/board/play-board";
import { Segmented } from "@/components/ui/kit";

export default function SessionSetup({
  scout,
  report: r,
  initialColor,
}: {
  scout: Scout;
  report: Report;
  initialColor: PlayingColor;
}) {
  const [yours, setYours] = useState<PlayingColor>(initialColor);
  const [position, setPosition] = useState(START_POSITION);
  const [session, setSession] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [info, setInfo] = useState<BotInfo | null>(null);
  const [error, setError] = useState("");
  const [training, setTraining] = useState(false);
  const readiness = botReadiness(info);
  const theirs = opponentColor(yours);
  const positions = useMemo(() => rehearsalPositions(r, yours), [r, yours]);
  const opponent = useMemo(
    () => ({
      playerId: r.player.id,
      username: r.player.username,
      color: theirs,
      timeClass: r.timeClass,
      scoutId: scout.id,
    }),
    [r.player.id, r.player.username, r.timeClass, theirs, scout.id],
  );

  useEffect(() => {
    rememberScout({
      id: scout.id,
      username: r.player.username,
      platform: r.player.platform,
      timeClass: r.timeClass,
      games: r.gamesAnalysed,
      at: new Date().toISOString(),
    });
    const ctl = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      try {
        const next = await api.bot(r.player.id, r.timeClass);
        if (ctl.signal.aborted) return;
        setInfo(next);
        setError("");
      } catch {
        if (!ctl.signal.aborted)
          setError("Model status is unavailable. You can still try a rehearsal; any fallback is labelled.");
      }
      if (!ctl.signal.aborted) timer = setTimeout(refresh, 5000);
    };
    void refresh();
    return () => {
      ctl.abort();
      clearTimeout(timer);
    };
  }, [r.player.id, r.player.username, r.player.platform, r.timeClass, r.gamesAnalysed, scout.id]);

  async function train() {
    setTraining(true);
    setError("");
    try {
      await api.trainBot(r.player.id, r.timeClass);
      setInfo(await api.bot(r.player.id, r.timeClass));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start training. Try again.");
    } finally {
      setTraining(false);
    }
  }

  return (
    <main className="page-shell flex flex-col gap-7">
      <Link href="/play" className="inline-flex items-center gap-2 text-sm text-muted">
        <ArrowLeft size={15} /> Choose opponent
      </Link>
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-2">
          <p className="eyebrow">Opponent rehearsal · {r.timeClass}</p>
          <h1 className="page-title">Play against {r.player.username}</h1>
          <p className="text-soft">
            {r.gamesAnalysed} games in this repertoire ·{" "}
            {r.player.platform === "chesscom"
              ? "Chess.com"
              : r.player.platform === "upload"
                ? "PGN archive"
                : "Lichess"}
          </p>
        </div>
        <Link href={`/scout/${scout.id}?tab=plan&you=${yours}`} className="secondary-action">
          <BookOpen size={16} /> Battle plan
        </Link>
      </header>
      {playing && (
        <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-panel px-4 py-3">
          <p className="text-sm text-soft">
            You have {yours}. {r.player.username} has {theirs}. Engine hints start off.
          </p>
          <button onClick={() => setPlaying(false)} className="text-sm font-semibold text-mint">
            Change setup
          </button>
        </section>
      )}
      {!playing && (
        <section className="grid gap-6 rounded-2xl border border-line bg-panel p-5 md:p-6 lg:grid-cols-[1fr_1fr]">
          <div className="flex flex-col gap-4">
            <h2 className="text-lg font-semibold">Set up your rehearsal</h2>

            <Segmented
              label="Your colour"
              value={yours}
              onChange={(v) => {
                setYours(v);
                setPosition(START_POSITION);
              }}
              options={[
                { value: "white", label: "I have White" },
                { value: "black", label: "I have Black" },
              ]}
            />
            <label className="flex flex-col gap-2 text-sm">
              Start from
              <select className="field" value={position} onChange={(e) => setPosition(e.target.value)}>
                <option value={START_POSITION}>The starting position</option>
                {positions.map((p) => (
                  <option key={p.id} value={p.fen}>
                    After {p.label}
                  </option>
                ))}
              </select>
            </label>
            <button
              onClick={() => {
                setSession((s) => s + 1);
                setPlaying(true);
              }}
              className="primary-action"
            >
              <Swords size={18} /> Play as {yours} <ArrowRight size={17} />
            </button>
          </div>
          <div
            className="flex flex-col gap-3 border-t border-line pt-5 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0"
            aria-live="polite"
          >
            <p className="eyebrow">Opponent model</p>
            <h2 className="text-lg font-semibold">{readiness.title}</h2>
            <p className="text-sm leading-relaxed text-soft">{readiness.detail}</p>
            {info?.bot?.personal && info.bot.metrics && (
              <p className="text-sm text-muted">
                Held-out move match: {Math.round(info.bot.metrics.tuned.top1 * 100)}%. This measures matching unseen
                historical moves, not playing strength.
              </p>
            )}
            {info && info.job?.status !== "queued" && info.job?.status !== "running" && (
              <button
                disabled={training}
                onClick={train}
                className="text-left text-sm font-semibold text-mint disabled:opacity-50"
              >
                {training
                  ? "Starting training…"
                  : info.bot?.personal
                    ? "Refresh their personal model"
                    : "Train their personal model"}
              </button>
            )}
            {error && (
              <p role="alert" className="text-sm text-loss">
                {error}
              </p>
            )}
          </div>
        </section>
      )}
      {playing && (
        <PlayBoard
          key={`${scout.id}-${session}`}
          initialFen={position}
          orientation={yours}
          opponent={opponent}
          startInPlayMode
          assistant={{ scoutId: scout.id }}
        />
      )}
      <p className="text-sm text-muted">
        A preparation tool for before and after your games. Model replies approximate historical tendencies; engine
        fallback moves are labelled.
      </p>
    </main>
  );
}
