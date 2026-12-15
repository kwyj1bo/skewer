import { expect, test } from "@playwright/test";

const scoutId = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const secret = "sk-ant-test-only-not-a-real-key-123456";
const start = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

async function mockPlayer(page: import("@playwright/test").Page) {
  await page.route("**/api/**", async (route) => {
    const url = route.request().url();
    let body: unknown = {};
    if (url.includes(`/api/scouts/${scoutId}`)) body = {
      id: scoutId, status: "done", report: {
        player: { id: 7, username: "PreparedPlayer", platform: "chesscom", ratings: {} },
        gamesAnalysed: 100, timeClass: "rapid", mistakes: [], deep: { puzzles: [] }, patterns: {},
      },
    };
    else if (url.includes("/bot")) body = { baseModel: "base-1500", job: { kind: "ml.bot", status: "running" } };
    else if (url.includes("/moves?")) body = { total: 0, moves: [] };
    else if (url.endsWith("/api/me")) body = { user: null };
    await route.fulfill({ json: body });
  });
}

test("coach sends an ephemeral key and the exact last-move position", async ({ page }, testInfo) => {
  await mockPlayer(page);
  let headers: Record<string, string> = {};
  let payload: { context?: { fen: string; previousFen: string; lastMove: string } } = {};
  await page.route("**/assistant/threads", (route) => route.fulfill({ json: { id: "practice-thread" } }));
  await page.route("**/assistant/threads/practice-thread/ask", async (route) => {
    headers = route.request().headers();
    payload = route.request().postDataJSON();
    await route.fulfill({ contentType: "text/event-stream", body:
      'event: tool_call\ndata: {"name":"engine_eval"}\n\nevent: answer\ndata: {"text":"a3 is legal. Compare the position before and after the move.","verified":true}\n\n',
    });
  });
  await page.goto(`/play?scout=${scoutId}`);
  await page.getByRole("combobox", { name: "Human model", exact: true }).selectOption("resnet");
  await page.getByRole("checkbox", { name: /Practise with a general model/ }).check();
  await page.getByRole("button", { name: "Play as white" }).click();
  await page.getByRole("button", { name: "Connect AI", exact: true }).click();
  await page.getByLabel("Anthropic API key").fill(secret);
  await page.getByLabel("AI model").selectOption("claude-sonnet-4-6");
  await page.getByRole("button", { name: "Connect key", exact: true }).click();
  await page.locator('[data-square="a2"]').click();
  await page.locator('[data-square="a3"]').click();
  await page.getByRole("button", { name: "Why was the last move good or bad?" }).click();
  await expect(page.getByText("a3 is legal. Compare the position before and after the move.")).toBeVisible();
  expect(headers["x-assistant-api-key"]).toBe(secret);
  expect(headers["x-assistant-model"]).toBe("claude-sonnet-4-6");
  expect(payload.context?.previousFen).toBe(start);
  expect(payload.context?.lastMove).toBe("a2a3");
  expect(payload.context?.fen).toContain("P7/1PPPPPPP");
  const browserStorage = await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }));
  expect(browserStorage).not.toContain(secret);
  expect(browserStorage).not.toContain("claude-sonnet-4-6");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath("practice-coach.png"), fullPage: true });
  await page.reload();
  await page.getByRole("combobox", { name: "Human model", exact: true }).selectOption("resnet");
  await page.getByRole("checkbox", { name: /Practise with a general model/ }).check();
  await page.getByRole("button", { name: "Play as white" }).click();
  await expect(page.getByRole("button", { name: "Connect AI", exact: true })).toBeVisible();
});

test("training requests full public history with the selected time control", async ({ page }) => {
  await mockPlayer(page);
  let trainingUrl = "";
  await page.route("**/api/players/7/bot**", async (route) => {
    if (route.request().method() === "POST") trainingUrl = route.request().url();
    await route.fulfill({ json: { baseModel: "base-1500", queued: true } });
  });
  await page.goto(`/play?scout=${scoutId}`);
  await page.getByRole("button", { name: "Train on full public history", exact: true }).click();
  expect(trainingUrl).toContain("fullHistory=true");
  expect(trainingUrl).toContain("modelFamily=maia3");
  expect(trainingUrl).toContain("timeClass=rapid");
  await expect(page.getByRole("button", { name: "Play as white" })).toBeDisabled();
});

test("completed full training revokes a previous stand-in choice and refuses engine substitution", async ({ page }) => {
  await mockPlayer(page);
  await page.clock.install();
  let full = false;
  let engineCalls = 0;
  await page.route("**/api/analyse", async (route) => {
    engineCalls++;
    await route.fulfill({ json: { lines: [] } });
  });
  await page.route("**/api/bots/99.onnx", (route) => route.fulfill({ status: 404, body: "missing model" }));
  await page.route("**/api/players/7/bot**", (route) => route.fulfill({ json: {
    baseModel: "base-1500", modelUrl: "/api/bots/99.onnx",
    bot: { id: 99, personal: true, games: 2000, positions: 50000, temperature: 1,
      metrics: { historyScope: full ? "full_public" : "recent", coverage: { complete: full } } },
  } }));
  await page.goto(`/play?scout=${scoutId}&color=black`);
  await expect(page.getByText("Partial personal model", { exact: true })).toBeVisible();
  await page.getByRole("combobox", { name: "Human model", exact: true }).selectOption("resnet");
  await page.getByRole("checkbox", { name: /Practise with a general model/ }).check();
  full = true;
  await page.clock.fastForward(5500);
  await expect(page.getByText("Personal model ready", { exact: true })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: /Practise with a general model/ })).toHaveCount(0);
  await page.getByRole("combobox", { name: "Playing style", exact: true }).selectOption("raw");
  await page.getByRole("button", { name: "Play as black" }).click();
  await expect(page.getByText(/No engine move was substituted/)).toBeVisible();
  expect(engineCalls).toBe(0);
});
