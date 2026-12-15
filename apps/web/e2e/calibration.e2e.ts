import { expect, test } from "@playwright/test";

const scoutId = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const calibration = {
  version: 1, policyVersion: "quality-v1", status: "ready", modelSha256: "personal-artifact",
  modelId: 73, playerId: 23, timeClass: "rapid",
  engine: { name: "Stockfish fixture", rootNodes: 60000, candidateNodes: 180000, threads: 1, hashMb: 16 },
  parameters: { penalty: 2 },
  validation: { positions: 96, games: 48, humanMeanLossCp: 25, botMeanLossCp: 25 },
  test: { positions: 96, games: 45, humanMeanLossCp: 27, botMeanLossCp: 28, gapCp: 1, meanLossCi95: [-5, 7], moveMatch: 0.4 },
};

for (const platform of ["lichess", "chesscom"]) {
  test(`${platform}: explicit guided ResNet practice calibrates before play`, async ({ page }) => {
    const username = platform === "lichess" ? "NewLichessOpponent" : "NewChessComOpponent";
    let requested = false;
    let calibrationUrl = "";
    const searches: { nodes: number; searchMoves?: string[] }[] = [];
    await page.route("**/api/**", async (route) => {
      const url = route.request().url();
      let body: unknown = { user: null };
      if (url.includes(`/api/scouts/${scoutId}`)) body = { id: scoutId, status: "done", report: {
        player: { id: 23, username, platform, ratings: {} }, timeClass: "rapid", gamesAnalysed: 100, mistakes: [], patterns: {}, deep: { puzzles: [] },
      } };
      else if (url.includes("/bot/calibrate")) { requested = true; calibrationUrl = url; body = { queued: true }; }
      else if (url.includes("/bot")) body = {
        baseModel: "base-1500", engineVersion: "Stockfish fixture", modelUrl: "/models/base-1500.onnx",
        bot: { id: 73, playerId: 23, timeClass: "rapid", sha256: "personal-artifact", personal: true, games: 300, positions: 9000, temperature: 1,
          metrics: { historyScope: "full_public", coverage: { complete: true }, ...(requested ? { calibration } : {}) } },
      };
      else if (url.includes("/moves?")) body = { total: 100, moves: [{ uci: "a2a3", san: "a3", count: 100, score: 0.5 }] };
      else if (url.endsWith("/api/analyse")) {
        const request = route.request().postDataJSON();
        searches.push(request);
        const moves = request.searchMoves ?? ["e2e4", "d2d4", "g1f3"];
        body = { engineVersion: "Stockfish fixture", lines: moves.map((move: string) => ({ move, san: "", cp: 0, pv: [move], pvSan: [], depth: 12 })) };
      }
      await route.fulfill({ json: body });
    });
    await page.goto(`/play?scout=${scoutId}&color=black`);
    await page.getByRole("combobox", { name: "Human model", exact: true }).selectOption("resnet");
    await expect(page.getByRole("combobox", { name: "Playing style", exact: true })).toHaveValue("human");
    await page.getByRole("combobox", { name: "Playing style", exact: true }).selectOption("calibrated");
    await expect(page.getByRole("button", { name: "Play as black" })).toBeDisabled();
    await expect(page.getByText("Opponent calibration ready", { exact: true })).toBeVisible({ timeout: 12000 });
    expect(calibrationUrl).toContain("/api/players/23/bot/calibrate?timeClass=rapid");
    await page.getByRole("button", { name: "Play as black" }).click();
    await expect(page.getByText(/Calibrated (opponent choice|engine alternative):/)).toBeVisible({ timeout: 20000 });
    expect(searches.map((r) => r.nodes)).toEqual([60000, 180000]);
    expect(searches[1].searchMoves?.length).toBeLessThanOrEqual(8);
  });
}

test("a stand-in game keeps its model and admission after background training finishes", async ({ page }) => {
  await page.clock.install();
  let trained = false;
  await page.route("**/api/**", async (route) => {
    const url = route.request().url();
    let body: unknown = { user: null };
    if (url.includes(`/api/scouts/${scoutId}`)) body = { id: scoutId, status: "done", report: {
      player: { id: 23, username: "TrainingOpponent", platform: "lichess", ratings: {} }, timeClass: "rapid", gamesAnalysed: 100, mistakes: [], patterns: {}, deep: { puzzles: [] },
    } };
    else if (url.includes("/bot")) body = { baseModel: "base-1500", modelUrl: "/models/base-1500.onnx",
      bot: { id: trained ? 74 : 73, personal: trained, games: 300, positions: 9000, temperature: 1,
        metrics: { historyScope: trained ? "full_public" : "recent", coverage: { complete: trained } } } };
    else if (url.includes("/moves?") || url.endsWith("/api/analyse")) {
      const fen = url.endsWith("/api/analyse") ? route.request().postDataJSON().fen : new URL(url).searchParams.get("fen");
      const first = fen.includes("PPPPPPPP");
      const move = first ? "e2e4" : "f1c4";
      body = url.endsWith("/api/analyse") ? { lines: [{ move, san: first ? "e4" : "Bc4", cp: 0, pv: [move], pvSan: [], depth: 12 }] }
        : { total: 100, moves: [{ uci: move, san: first ? "e4" : "Bc4", count: 100, score: 0.5 }] };
    }
    await route.fulfill({ json: body });
  });
  await page.goto(`/play?scout=${scoutId}&color=black`);
  await page.getByRole("combobox", { name: "Human model", exact: true }).selectOption("resnet");
  await page.getByRole("combobox", { name: "Playing style", exact: true }).selectOption("prepared");
  await page.getByRole("checkbox", { name: /Practise with a general model/ }).check();
  await page.getByRole("button", { name: "Play as black" }).click();
  await expect(page.getByRole("button", { name: "e4", exact: true })).toBeVisible();
  trained = true;
  await page.clock.fastForward(5500);
  await page.locator('[data-square="e7"]').click();
  await page.locator('[data-square="e5"]').click();
  await expect(page.getByRole("button", { name: "Bc4", exact: true })).toBeVisible();
  await expect(page.getByText(/personal model is unavailable/)).toHaveCount(0);
});
