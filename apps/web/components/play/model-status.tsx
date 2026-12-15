"use client";

import { BrainCircuit, Check, LoaderCircle } from "lucide-react";
import type { BotInfo } from "@/lib/types";
import { botReadiness, personalModelReady } from "@/lib/opponent";
import CalibrationStatus from "./calibration-status";

export default function ModelStatus({ info, training, error, onTrain, onCalibrate }: {
  info: BotInfo | null; training: boolean; error: string; onTrain: () => void; onCalibrate: () => void;
}) {
  const state = botReadiness(info);
  const busy = training || info?.job?.status === "queued" || info?.job?.status === "running";
  const personal = personalModelReady(info);
  const test = info?.bot?.metrics?.test;
  return (
    <div className="flex flex-col gap-3" aria-live="polite">
      <div className="flex items-center gap-2">
        {busy ? <LoaderCircle size={16} className="animate-spin text-mint" /> : personal ? <Check size={16} className="text-mint" /> : <BrainCircuit size={16} className="text-muted" />}
        <h3 className="text-sm font-semibold">{state.title}</h3>
      </div>
      <p className="text-xs leading-relaxed text-muted">{state.detail}</p>
      {info?.available === false && <p className="text-xs text-warn">Maia-3 is not configured on this server. Choose the ResNet baseline or ask the operator to configure Maia-3.</p>}
      {info?.coverage && <p className="text-xs text-soft">
        {info.coverage.fetchedGames.toLocaleString()} public games imported · {info.coverage.fullHistory
          ? info.coverage.complete ? "Full archive import complete" : "Full archive import in progress"
          : "Recent-game import"}
      </p>}
      {info?.bot && info.bot.baseModel !== "maia3-5m" && <CalibrationStatus info={info} onCalibrate={onCalibrate} />}
      {info?.job?.progress && <p className="text-xs text-soft">
        {info.job.progress.stage}{info.job.progress.epoch ? ` · epoch ${info.job.progress.epoch}/${info.job.progress.epochs}` : ""}
        {info.job.progress.total > 0 ? ` · ${Math.round(100 * info.job.progress.completed / info.job.progress.total)}%` : ""}
      </p>}
      {info?.bot?.baseModel === "maia3-5m" && <p className="text-xs text-soft">Maia-3 · chronological game holdouts · human moves only</p>}
      {info?.bot && <details className="text-xs">
        <summary className="cursor-pointer font-semibold text-soft">Neural model details</summary>
        <dl className="grid grid-cols-3 gap-3 border-y border-line py-3 text-xs">
        <div><dt className="text-muted">Games learned</dt><dd className="mt-1 font-mono text-base text-fg">{info.bot.games.toLocaleString()}</dd></div>
        <div><dt className="text-muted">Move examples</dt><dd className="mt-1 font-mono text-base text-fg">{info.bot.positions.toLocaleString()}</dd></div>
        <div><dt className="text-muted">Validation match</dt><dd className="mt-1 font-mono text-base text-fg">{info.bot.metrics?.tuned ? `${Math.round(info.bot.metrics.tuned.top1 * 100)}%` : "—"}</dd></div>
        </dl>
      {test && info?.bot && <p className="text-xs text-soft">
        Independent test{test.deployed ? " (exported model)" : " (before export)"}: {Math.round((test.deployed ?? test.selected).top1 * 100)}% move match across {info.bot.metrics.test_positions?.toLocaleString()} moves in {info.bot.metrics.test_games} unseen games.
      </p>}
        <p className="pt-2 leading-relaxed text-muted">Validation match measures move prediction, not playing strength.</p>
      </details>}
      {info?.bot?.metrics?.dataset_limited && <p className="text-xs text-warn">This model used a limited sample of the archive.</p>}
      {info?.bot && info.bot.metrics?.historyScope !== "full_public" && <p className="text-xs text-warn">This model predates full-history training or used a recent sample.</p>}
      {info?.job?.status === "dead" && <p className="text-xs text-loss">{info.job.error || "Training stopped. Please try again."}</p>}
      {error && <p role="alert" className="text-sm text-loss">{error}</p>}
      <button disabled={busy || !info || info.available === false} onClick={onTrain} className="secondary-action text-xs disabled:cursor-not-allowed disabled:opacity-50">
        {busy ? (info?.job?.kind === "bot.fetch" ? "Importing public games…" : "Training in progress…") : personal ? "Retrain on full public history" : "Train on full public history"}
      </button>
      <p className="text-xs leading-relaxed text-muted">Public, finished standard games for this time control. Ineligible moves are excluded.</p>
    </div>
  );
}
