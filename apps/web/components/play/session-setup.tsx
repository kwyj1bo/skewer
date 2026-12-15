"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ArrowLeft, ArrowRight, BookOpen, Swords } from "lucide-react";
import { api } from "@/lib/api";
import { modelCalibration, personalModelReady, opponentColor, rehearsalPositions, START_POSITION, type PlayingColor } from "@/lib/opponent";
import { rememberScout } from "@/lib/recent";
import type { BotInfo, Report, Scout } from "@/lib/types";
import BoardPreview from "./board-preview";
import ModelStatus from "./model-status";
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
  const [sessionModel, setSessionModel] = useState<BotInfo | null>(null);
  const [sessionPersonalOnly, setSessionPersonalOnly] = useState(true);
  const [info, setInfo] = useState<BotInfo | null>(null);
  const [error, setError] = useState("");
  const [training, setTraining] = useState(false);
  const [standIn, setStandIn] = useState(false);
  const [practiceMode, setPracticeMode] = useState<"human" | "calibrated" | "prepared" | "raw">("human");
  const [modelFamily, setModelFamily] = useState<"resnet" | "maia3">("maia3");
  const [searchBudget, setSearchBudget] = useState(2400);
  const ready = personalModelReady(info);
  const calibrated = modelCalibration(info);
  const canStart = info?.available !== false && (ready || (standIn && (modelFamily === "resnet" || !!info?.modelUrl))) && (practiceMode !== "calibrated" || !!calibrated);
  const requirePersonal = playing ? sessionPersonalOnly : ready || !standIn;
  const theirs = opponentColor(yours);
  const positions = useMemo(() => rehearsalPositions(r, yours), [r, yours]);
  const opponent = useMemo(
    () => ({
      playerId: r.player.id,
      username: r.player.username,
      color: theirs,
      timeClass: r.timeClass,
      scoutId: scout.id,
      personalOnly: requirePersonal,
      practiceMode,
      modelFamily,
      searchBudgetMs: searchBudget,
      modelSnapshot: sessionModel ?? undefined,
    }),
    [r.player.id, r.player.username, r.timeClass, theirs, scout.id, requirePersonal, practiceMode, modelFamily, searchBudget, sessionModel],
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
    const requested = new Set<number>();
    const refresh = async () => {
      try {
        const next = await api.bot(r.player.id, r.timeClass, modelFamily);
        if (ctl.signal.aborted) return;
        setInfo(next);
        setError("");
        const c = next.bot?.metrics?.calibration;
        const busy = ["queued", "running"].includes(next.calibrationJob?.status ?? "");
        const insufficient = c?.version === 1 && c.modelSha256 === next.bot?.sha256 && c.status === "insufficient";
        if (modelFamily === "resnet" && practiceMode === "calibrated" && next.bot?.sha256 && !modelCalibration(next) && !insufficient && !busy
          && next.calibrationJob?.status !== "dead" && !requested.has(next.bot.id)) {
          requested.add(next.bot.id);
          await api.calibrateBot(r.player.id, r.timeClass);
        }
      } catch {
        if (!ctl.signal.aborted)
          setError("Model status is unavailable. Retry before starting a personal-model game.");
      }
      if (!ctl.signal.aborted) timer = setTimeout(refresh, 5000);
    };
    void refresh();
    return () => {
      ctl.abort();
      clearTimeout(timer);
    };
  }, [r.player.id, r.player.username, r.player.platform, r.timeClass, r.gamesAnalysed, scout.id, modelFamily, practiceMode]);

  async function train() {
    setTraining(true);
    setError("");
    try {
      await api.trainBot(r.player.id, r.timeClass, true, modelFamily);
      setInfo(await api.bot(r.player.id, r.timeClass, modelFamily));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start training. Try again.");
    } finally {
      setTraining(false);
    }
  }

  async function calibrate() {
    setError("");
    try {
      await api.calibrateBot(r.player.id, r.timeClass);
      setInfo(await api.bot(r.player.id, r.timeClass, modelFamily));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start calibration.");
    }
  }

  return (
    <main className="page-shell flex flex-col gap-4">
      <Link href="/play" className="inline-flex items-center gap-2 text-sm text-muted">
        <ArrowLeft size={15} /> Choose opponent
      </Link>
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-2">
          <p className="eyebrow">Preparation / {r.timeClass}</p>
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
            You have {yours}. {r.player.username} has {theirs}. Engine hints start off. {practiceMode === "calibrated" ? "Opponent calibration on." : practiceMode === "prepared" ? "Tactical checks on." : "Human simulation, no engine corrections."}
          </p>
          <button onClick={() => setPlaying(false)} className="text-sm font-semibold text-mint">
            Change setup
          </button>
        </section>
      )}
      {!playing && (
        <div className="preparation-grid">
          <BoardPreview opponent={r.player.username} orientation={yours} fen={position} />
          <section className="flex min-w-0 flex-col bg-panel">
            <div className="border-b border-line px-5 py-4">
              <p className="eyebrow">Your practice session</p>
              <h2 className="mt-1 text-lg font-semibold">Set up your rehearsal</h2>
            </div>
            <div className="flex flex-col gap-4 p-5">
              <Segmented label="Your colour" value={yours} onChange={(v) => {
                setYours(v); setPosition(START_POSITION);
              }} options={[{ value: "white", label: "I have White" }, { value: "black", label: "I have Black" }]} />
              <label className="flex flex-col gap-2 text-sm">Start from
                <select className="field" value={position} onChange={(e) => setPosition(e.target.value)}>
                  <option value={START_POSITION}>The starting position</option>
                  {positions.map((p) => <option key={p.id} value={p.fen}>After {p.label}</option>)}
                </select>
              </label>
              <label className="flex flex-col gap-2 text-sm">Human model
                <select className="field" value={modelFamily} onChange={(e) => {
                  setModelFamily(e.target.value as typeof modelFamily); setInfo(null); setStandIn(false); setPracticeMode("human");
                }}>
                  <option value="maia3">Maia-3 · personalized transformer</option>
                  <option value="resnet">Skewer ResNet · baseline</option>
                </select>
              </label>
              <label className="flex flex-col gap-2 text-sm">Playing style
                <select className="field" value={practiceMode} onChange={(e) => setPracticeMode(e.target.value as typeof practiceMode)}>
                  <option value="human">Human simulation · learned moves only</option>
                  {modelFamily === "resnet" && <option value="calibrated">Guided practice · engine quality calibration</option>}
                  {modelFamily === "resnet" && <option value="prepared">Guided practice · tactical checks</option>}
                  <option value="raw">Human simulation · legacy alias</option>
                </select>
              </label>
              {practiceMode === "prepared" && <label className="flex flex-col gap-2 text-sm">Search budget per reply
                <select className="field" value={searchBudget} onChange={(e) => setSearchBudget(Number(e.target.value))}>
                  <option value={1200}>Quick · 1.2 seconds</option>
                  <option value={2400}>Balanced · 2.4 seconds</option>
                  <option value={4000}>Thorough · 4 seconds</option>
                </select>
              </label>}
              <p className="text-xs leading-relaxed text-muted">{practiceMode === "calibrated"
                ? "Uses this player's measured move quality and learned preferences. Calibration runs automatically after training and uses a fixed search budget. It does not establish an Elo rating."
                : practiceMode === "prepared"
                ? "Your opponent's model supplies the style. Stockfish checks the choices and can correct tactical errors. Search can take longer when the engine is busy."
                : "Samples the learned legal move distribution. It can reproduce mistakes. No Stockfish corrections or forced opening moves influence its replies."}</p>
              {practiceMode === "calibrated" && !calibrated && <p className="text-xs text-warn">Waiting for opponent calibration. You can explicitly choose tactical checks or raw imitation while it completes.</p>}
              <button disabled={!canStart} onClick={() => { setSessionModel(info); setSessionPersonalOnly(ready || !standIn); setSession((s) => s + 1); setPlaying(true); }} className="primary-action">
                <Swords size={17} /> Play as {yours} <ArrowRight size={16} />
              </button>
              {!ready && <label className="flex items-start gap-2 text-xs leading-relaxed text-muted">
                <input type="checkbox" disabled={modelFamily === "maia3" && !info?.modelUrl} checked={standIn} onChange={(e) => { setStandIn(e.target.checked); if (e.target.checked && practiceMode === "calibrated") setPracticeMode("human"); }} className="mt-0.5 accent-mint" />
                Practise with a general model or the current partial model while waiting. Full-history training is not ready.
              </label>}
            </div>
            <div className="border-t border-line p-5">
              <ModelStatus info={info} training={training} error={error} onTrain={train} onCalibrate={calibrate} />
            </div>
          </section>
        </div>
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
        A preparation tool for before and after your games. Human simulation approximates historical choices, including mistakes. Stockfish remains available for analysis.
      </p>
    </main>
  );
}
