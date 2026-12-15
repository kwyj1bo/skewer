import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { Chess } from "chess.js";

const scoutId = "dddddddd-dddd-dddd-dddd-dddddddddddd";

for (const historical of [false, true]) {
  test(`real Maia ONNX ${historical ? "with historical mixture" : "without history"} replies without Stockfish or an opening override`, async ({ page }, testInfo) => {
    test.skip(!process.env.MAIA3_ONNX && !process.env.MAIA3_MODEL_HTTP_URL, "Set MAIA3_ONNX or MAIA3_MODEL_HTTP_URL to an exported Maia-3 model");
    const model = process.env.MAIA3_MODEL_HTTP_URL ? undefined : await readFile(process.env.MAIA3_ONNX!);
    const metadata = JSON.parse(await readFile(process.env.MAIA3_METRICS!, "utf8"));
    const history = JSON.parse(await readFile("e2e/fixtures/maia-history.json", "utf8"));
    let engineCalls = 0, historyCalls = 0, modelCalls = 0;
    await page.route("**/api/**", async (route) => {
      const url = route.request().url();
      if (url.endsWith("/api/bots/71.onnx")) {
        modelCalls++;
        if (process.env.MAIA3_MODEL_HTTP_URL) return route.fulfill({ status: 302, headers: { location: process.env.MAIA3_MODEL_HTTP_URL } });
        return route.fulfill({ contentType: "application/octet-stream", body: model });
      }
      if (url.endsWith("/api/bots/71/history")) {
        historyCalls++;
        return route.fulfill({ json: history });
      }
      if (url.endsWith("/api/analyse")) {
        engineCalls++;
        return route.fulfill({ status: 503, json: { error: "Stockfish disabled for this test" } });
      }
      let body: unknown = { user: null };
      if (url.includes(`/api/scouts/${scoutId}`)) body = { id: scoutId, status: "done", report: {
        player: { id: 7, username: "MeasuredOpponent", platform: "lichess", ratings: {} },
        gamesAnalysed: metadata.games, timeClass: "blitz", mistakes: [], patterns: {}, deep: { puzzles: [] },
      } };
      else if (url.includes("/bot")) body = { modelFamily: "maia3", available: true, baseModel: metadata.base_model ?? "maia3-5m", modelUrl: "/api/bots/71.onnx",
        ...(historical ? { historyUrl: "/api/bots/71/history" } : {}),
        bot: { id: 71, baseModel: metadata.base_model ?? "maia3-5m", personal: metadata.personal, games: metadata.games,
          positions: metadata.loaded_positions, temperature: 0,
          metrics: { ...metadata, historyScope: "recent", coverage: { complete: false } } } };
      // A deliberately dominant historical book must not override neural policy inference.
      else if (url.includes("/moves?")) body = { total: 100, moves: [{ uci: "a2a3", san: "a3", count: 100 }] };
      await route.fulfill({ json: body });
    });
    await page.goto(`/play?scout=${scoutId}&color=black`);
    await expect(page.getByRole("combobox", { name: "Human model", exact: true })).toHaveValue("maia3");
    await expect(page.getByRole("combobox", { name: "Playing style", exact: true })).toHaveValue("human");
    await expect(page.getByRole("button", { name: "Play as black" })).toBeDisabled();
    await page.getByRole("checkbox", { name: /Practise with a general model/ }).check();
    await page.getByRole("button", { name: "Play as black" }).click();
    await expect(page.getByText(/Human simulation: no opening override or Stockfish correction/)).toBeVisible({ timeout: 30000 });
    expect(engineCalls).toBe(0);
    expect(modelCalls).toBeGreaterThan(0);
    expect(historyCalls).toBe(historical ? 1 : 0);
    if (historical) await expect(page.getByText(/played f3 \(100%\)/)).toBeVisible();
    const downloadReady = page.waitForEvent("download");
    await page.getByRole("button", { name: "Export game PGN" }).click();
    const download = await downloadReady;
    const game = new Chess();
    game.loadPgn(await readFile((await download.path())!, "utf8"));
    expect(game.history()).toHaveLength(1);
    expect(game.history()[0]).not.toBe("a3");
    if (historical) expect(game.history()[0]).toBe("f3");
    else expect(game.history()[0]).not.toBe("f3");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath("maia-human-simulation.png"), fullPage: true });
  });
}
