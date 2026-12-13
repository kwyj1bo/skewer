import { Chess } from "chess.js";
import { describe, expect, it, vi } from "vitest";
import { choosePracticeMove, type PracticeAnalysis } from "../bot/practice-policy";
import { qualityProbabilities } from "../bot/quality-policy";
import { modelCalibration } from "../opponent";
import type { BotInfo, QualityCalibration } from "../types";
import parity from "../../../../services/ml/tests/fixtures/quality-v1.json";

const calibration: QualityCalibration = {
  version: 1, policyVersion: "quality-v1", status: "ready", modelSha256: "model-a",
  modelId: 1, playerId: 2, timeClass: "blitz",
  engine: { name: "Stockfish test", rootNodes: 60000, candidateNodes: 180000, threads: 1, hashMb: 16 },
  parameters: { penalty: 2 },
  test: { positions: 48, games: 24, humanMeanLossCp: 20, botMeanLossCp: 21, gapCp: 1, meanLossCi95: [-4, 6], moveMatch: 0.4 },
};
const line = (move: string, cp: number) => ({ move, cp, san: "", pv: [move], pvSan: [], depth: 15 });
const info = { bot: { id: 1, playerId: 2, timeClass: "blitz", sha256: "model-a", metrics: { calibration } }, engineVersion: "Stockfish test" } as BotInfo;

describe("per-model opponent calibration", () => {
  for (const example of parity.cases) {
    it(`matches the ML distribution fixture: ${example.name}`, () => {
      const actual = qualityProbabilities(example.candidates, example.temperature, example.penalty);
      actual.forEach((p, i) => expect(p).toBeCloseTo(example.expected[i], 13));
    });
  }
  it("retains learned probabilities and changes their quality weighting", () => {
    const choices = [{ p: 0.9, cp: -200 }, { p: 0.1, cp: 0 }];
    expect(qualityProbabilities(choices, 1, 0)[0]).toBeCloseTo(0.9);
    const calibrated = qualityProbabilities(choices, 1, 2);
    expect(calibrated[0]).toBeCloseTo(0.14151355);
    expect(calibrated.reduce((a, b) => a + b)).toBeCloseTo(1);
  });

  it("rejects another model, old policy, unsupported settings and a changed engine", () => {
    expect(modelCalibration(info)).toEqual(calibration);
    expect(modelCalibration({ ...info, bot: { ...info.bot!, sha256: "model-b" } })).toBeUndefined();
    expect(modelCalibration({ ...info, bot: { ...info.bot!, playerId: 3 } })).toBeUndefined();
    expect(modelCalibration({ ...info, bot: { ...info.bot!, timeClass: "rapid" } })).toBeUndefined();
    expect(modelCalibration({ ...info, engineVersion: "Stockfish new" })).toBeUndefined();
    for (const patch of [{ status: "running" }, { policyVersion: "old" }, { parameters: { penalty: -1 } },
      { engine: { ...calibration.engine!, rootNodes: 1 } }]) {
      const altered = { ...calibration, ...patch } as QualityCalibration;
      expect(modelCalibration({ ...info, bot: { ...info.bot!, metrics: { ...info.bot!.metrics, calibration: altered } } })).toBeUndefined();
    }
  });

  it("uses the calibrated node budget and retains a learned error when evidence fits it", async () => {
    const analyse = vi.fn<PracticeAnalysis>(async () => ({ engineVersion: "Stockfish test", lines: [line("e2e4", 0), line("f2f3", -200)] }));
    const pick = await choosePracticeMove(new Chess(), [{ uci: "f2f3", p: 0.9 }, { uci: "e2e4", p: 0.1 }], {
      analyse, calibration: { ...calibration, parameters: { penalty: 0 } }, rand: () => 0.5,
    });
    expect(pick.uci).toBe("f2f3");
    expect(analyse.mock.calls[0]).toEqual([new Chess().fen(), 3, 3000, undefined, undefined, 60000]);
    expect(analyse.mock.calls[1][5]).toBe(180000);
    const checked = await choosePracticeMove(new Chess(), [{ uci: "f2f3", p: 0.9 }, { uci: "e2e4", p: 0.1 }], { analyse, rand: () => 0.5 });
    expect(checked.uci).toBe("e2e4");
  });

  it("rejects stale engine results before candidate search", async () => {
    const analyse = vi.fn(async () => ({ engineVersion: "Other engine", lines: [line("e2e4", 30)] }));
    await expect(choosePracticeMove(new Chess(), [{ uci: "e2e4", p: 1 }], { analyse, calibration })).rejects.toThrow(/engine changed/);
    expect(analyse).toHaveBeenCalledTimes(1);
  });

  it("calibrates Black using Black's evaluation perspective", async () => {
    const game = new Chess(); game.move("e4");
    const analyse = vi.fn(async () => ({ engineVersion: "Stockfish test", lines: [line("e7e5", 0), line("f7f6", 500)] }));
    const pick = await choosePracticeMove(game, [{ uci: "f7f6", p: 0.9 }, { uci: "e7e5", p: 0.1 }], {
      analyse, calibration, rand: () => 0.5,
    });
    expect(pick.uci).toBe("e7e5");
  });

  it("keeps the draw safeguard even with a zero quality penalty", async () => {
    const game = new Chess("8/8/6K1/8/3Q4/8/8/7k w - - 0 1");
    const analyse = vi.fn(async () => ({ engineVersion: "Stockfish test", lines: [line("g6g7", 1000), line("d4f2", 0)] }));
    const pick = await choosePracticeMove(game, [{ uci: "d4f2", p: 1 }], {
      analyse, calibration: { ...calibration, parameters: { penalty: 0 } }, rand: () => 0.99,
    });
    expect(pick.uci).toBe("g6g7");
  });

  it("retains a verified mate when a wider candidate search fails to rediscover it", async () => {
    const analyse = vi.fn<PracticeAnalysis>(async (_fen, _count, _ms, _signal, restricted) => ({
      engineVersion: "Stockfish test", lines: restricted ? [line("d2d4", 900), line("e2e4", 950)]
        : [{ ...line("d2d4", 1000), mate: 3 }],
    }));
    const pick = await choosePracticeMove(new Chess(), [{ uci: "e2e4", p: 0.9 }, { uci: "d2d4", p: 0.1 }], {
      analyse, calibration, rand: () => 0.5,
    });
    expect(pick.uci).toBe("d2d4");
  });
});
