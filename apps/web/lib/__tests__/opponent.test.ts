import { describe, expect, it } from "vitest";
import { botReadiness, opponentColor, playLink, rehearsalPositions } from "../opponent";
import type { BotInfo, BotMetrics, Report } from "../types";

describe("opponent rehearsal", () => {
  it("does not call a partial personal model ready while full-history training runs", () => {
    const partial = { modelUrl: "/api/bots/1.onnx", bot: { personal: true, games: 2000, metrics: { historyScope: "recent" } }, job: { status: "running" } } as BotInfo;
    expect(botReadiness(partial).title).toBe("Personal model training");
    expect(botReadiness({ ...partial, job: undefined }).title).toBe("Partial personal model");
  });

  it("maps the user's side to the other side and preserves the report", () => {
    expect(opponentColor("white")).toBe("black");
    expect(opponentColor("black")).toBe("white");
    expect(playLink("report-1", "black")).toBe("/play?scout=report-1&color=black");
  });

  it("does not call a general model personal when training did not improve it", () => {
    const info = {
      baseModel: "base-1500",
      modelUrl: "/api/bots/1.onnx",
      bot: { personal: false, games: 100 },
    } as BotInfo;
    expect(botReadiness(info).title).toBe("Historical repertoire ready");
    expect(botReadiness({ ...info, job: { status: "running", updatedAt: "" } }).title).toBe("Personal model training");
    expect(botReadiness({ ...info, bot: { ...info.bot!, personal: true } }).title).toBe("Partial personal model");
    expect(botReadiness({ ...info, bot: { ...info.bot!, personal: true,
      metrics: { historyScope: "full_public", coverage: { complete: true } } as BotMetrics,
    } }).title).toBe("Personal model ready");
    expect(botReadiness({ ...info, bot: { ...info.bot!, personal: true }, modelUrl: undefined }).title).not.toBe(
      "Personal model ready",
    );
  });

  it("reconstructs the position after their mistake and keeps the user's side to move", () => {
    const r = {
      mistakes: [
        {
          gameId: 1,
          ply: 2,
          playerColor: "black",
          fen: "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -",
          playedUci: "e7e5",
          moveNumber: "1...",
          played: "e5",
          opening: "King's Pawn",
          gameUrl: "https://lichess.org/example",
        },
        { gameId: 2, playerColor: "black", fen: "bad", playedUci: "e7e5" },
      ],
    } as Report;
    const positions = rehearsalPositions(r, "white");
    expect(positions).toHaveLength(1);
    expect(positions[0].fen).toContain("4p3/4P3");
    expect(positions[0].fen.split(" ")[1]).toBe("w");
    expect(rehearsalPositions(r, "black")).toHaveLength(0);
    const refuted = { ...r, deep: { refuted: [{ gameId: 1, ply: 2 }] } } as Report;
    expect(rehearsalPositions(refuted, "white")).toHaveLength(0);
  });
});
