"use client";

import { LoaderCircle } from "lucide-react";
import type { BotInfo } from "@/lib/types";
import { modelCalibration } from "@/lib/opponent";

export default function CalibrationStatus({ info, onCalibrate }: { info: BotInfo; onCalibrate: () => void }) {
  const c = info.bot?.metrics?.calibration;
  const accepted = modelCalibration(info);
  const busy = ["queued", "running"].includes(info.calibrationJob?.status ?? "");
  const failed = info.calibrationJob?.status === "dead";
  const title = busy ? "Calibrating against unseen games" : failed ? "Calibration stopped"
    : c?.status === "insufficient" ? "More calibration data needed"
    : accepted?.status === "limited" ? "Calibration complete · limited fit"
    : accepted ? "Opponent calibration ready" : "Opponent calibration pending";
  return (
    <section className="flex flex-col gap-3 border-t border-line pt-4 text-xs" aria-label="Opponent calibration">
      <h4 className="flex items-center gap-2 font-semibold text-fg">{busy && <LoaderCircle size={14} className="animate-spin" />}{title}</h4>
      {accepted?.test ? <>
        <p className="leading-relaxed text-soft">On {accepted.test.positions} unseen positions from {accepted.test.games} games:</p>
        <dl className="grid grid-cols-2 gap-3">
          <div><dt className="text-muted">Opponent’s average loss</dt><dd className="mt-1 font-mono text-base text-fg">{accepted.test.humanMeanLossCp.toFixed(1)} cp / move</dd></div>
          <div><dt className="text-muted">Bot’s expected loss</dt><dd className="mt-1 font-mono text-base text-fg">{accepted.test.botMeanLossCp.toFixed(1)} cp / move</dd></div>
        </dl>
        <p className="leading-relaxed text-muted">A lower loss means more precise play. Bot minus opponent: {accepted.test.gapCp.toFixed(1)} cp. The 95% range for this gap is {accepted.test.meanLossCi95.map((n) => n.toFixed(1)).join("–")} cp. Expected exact move match: {Math.round(accepted.test.moveMatch * 100)}%.</p>
        {accepted.status === "limited" && <p className="text-warn">The independent test still shows a quality gap. This profile has limited support.</p>}
      </> : <p className="leading-relaxed text-muted">{failed ? info.calibrationJob?.error ?? "Retry calibration." : c?.reason
        ?? (busy ? "Comparing the served neural model with the opponent’s real choices. Training games do not enter this test." : "A background check fits this player’s move quality after model training.")}</p>}
      {busy && c?.progress && <p className="font-mono text-muted">{c.progress.partition === "test" ? "Independent test" : "Fitting"} · {c.progress.completed} / {c.progress.total} positions checked</p>}
      <p className="leading-relaxed text-muted">Quality matching uses public games in this time control. It is not a verified online or offline Elo rating.</p>
      {!busy && !accepted && c?.status !== "insufficient" && <button className="secondary-action text-xs" onClick={onCalibrate}>{failed ? "Retry calibration" : "Calibrate this model"}</button>}
    </section>
  );
}
