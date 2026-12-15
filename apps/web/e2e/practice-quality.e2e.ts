import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { Chess } from "chess.js";

const before = "8/2p3k1/p1q5/1P2K1p1/p5q1/8/8/8 b - - 0 50";

test("a preferred book move cannot stalemate a winning practice game", async ({ page }) => {
  await page.route("**/api/**", async (route) => {
    const url = route.request().url();
    let body: unknown = { user: null };
    if (url.includes("/moves?")) body = { total: 10, moves: [{ uci: "a6b5", san: "axb5", count: 10, score: 1 }] };
    else if (url.includes("/bot")) body = { baseModel: "base-1500", modelUrl: "/unused.onnx", bot: { personal: true } };
    else if (url.endsWith("/api/analyse")) body = { lines: [{ move: "g4g3", san: "Qg3", cp: -1800, pv: ["g4g3"], pvSan: ["Qg3"], depth: 20 }] };
    await route.fulfill({ json: body });
  });
  await page.goto(`/board?${new URLSearchParams({ mode: "prepared", player: "1", name: "M4rpheus", color: "black", fen: before })}`);
  await expect(page.getByText("50.", { exact: true })).toBeVisible();
  await expect(page.getByText("Stalemate.", { exact: true })).toHaveCount(0);
  await expect(page.getByText("Checkmate. Black wins.", { exact: true })).toBeVisible();
  const downloadReady = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export game PGN" }).click();
  const download = await downloadReady;
  const game = new Chess();
  game.loadPgn(await readFile((await download.path())!, "utf8"));
  expect(game.isCheckmate()).toBe(true);
  expect(game.header().Black).toBe("M4rpheus");
  expect(game.header().Result).toBe("0-1");
});

test("checked practice pauses on engine failure and can retry the same move", async ({ page }) => {
  let searches = 0;
  await page.route("**/api/**", async (route) => {
    const url = route.request().url();
    let body: unknown = { user: null };
    if (url.includes("/moves?")) body = { total: 10, moves: [{ uci: "e2e4", san: "e4", count: 10, score: 0.5 }] };
    else if (url.includes("/bot")) body = { baseModel: "base-1500", modelUrl: "/unused.onnx", bot: { personal: true } };
    else if (url.endsWith("/api/analyse")) {
      if (++searches === 1) return route.fulfill({ status: 503, json: { error: "The engine is busy. Try again." } });
      body = { lines: [{ move: "e2e4", san: "e4", cp: 30, pv: ["e2e4"], pvSan: ["e4"], depth: 18 }] };
    }
    await route.fulfill({ json: body });
  });
  await page.goto("/board?player=1&name=M4rpheus&color=white&mode=prepared");
  await expect(page.getByText(/No unchecked move was played/)).toBeVisible();
  await expect(page.getByText("1.", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Retry opponent move" }).click();
  await expect(page.getByText("Historical style + Stockfish check: e4.", { exact: false })).toBeVisible();
  await expect(page.getByText("1.", { exact: true })).toBeVisible();
  expect(searches).toBe(3);
});
