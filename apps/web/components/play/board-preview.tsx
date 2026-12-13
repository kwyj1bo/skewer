"use client";

import { Chessboard } from "react-chessboard";
import { LockKeyhole, UserRound } from "lucide-react";
import { START_POSITION, type PlayingColor } from "@/lib/opponent";

export default function BoardPreview({
  opponent = "Your opponent", orientation = "white", fen = START_POSITION,
}: { opponent?: string; orientation?: PlayingColor; fen?: string }) {
  return (
    <div className="setup-board flex min-w-0 flex-col gap-3" aria-label="Practice board preview">
      <div className="player-strip">
        <span className="player-avatar"><UserRound size={19} /></span>
        <div className="flex flex-col gap-0.5">
          <strong className="text-sm">{opponent}</strong>
          <span className="text-xs text-muted">Personal opponent model</span>
        </div>
        <span className="ml-auto flex items-center gap-1.5 text-xs text-muted"><LockKeyhole size={12} /> Setup</span>
      </div>
      <div className="overflow-hidden rounded-sm">
        <Chessboard options={{
          id: "setup-board", position: fen, boardOrientation: orientation,
          allowDragging: false, allowDrawingArrows: false,
          darkSquareStyle: { backgroundColor: "#637469" },
          lightSquareStyle: { backgroundColor: "#d7dcd2" },
        }} />
      </div>
      <div className="player-strip">
        <span className="player-avatar bg-mint/10 text-mint"><UserRound size={19} /></span>
        <div className="flex flex-col gap-0.5">
          <strong className="text-sm">You · {orientation === "white" ? "White" : "Black"}</strong>
          <span className="text-xs text-muted">Offline preparation. No clock pressure.</span>
        </div>
      </div>
    </div>
  );
}
