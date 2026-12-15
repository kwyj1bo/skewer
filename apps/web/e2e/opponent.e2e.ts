import { expect, test } from "@playwright/test";

const scoutId = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const report = {
  player: { id: 7, username: "PreparedPlayer", platform: "chesscom", ratings: {} },
  gamesAnalysed: 100,
  timeClass: "rapid",
  mistakes: [],
  deep: { puzzles: [] },
  patterns: {},
};

for (const platform of ["Lichess", "Chess.com"]) {
  test(`${platform}: select a specific player, choose Black and start without hints`, async ({ page }, testInfo) => {
    let request: Record<string, unknown> = {};
    await page.route("**/api/**", async (route) => {
      const url = route.request().url();
      let body: unknown = {};
      if (url.endsWith("/api/me")) body = { user: null };
      else if (url.endsWith("/api/scouts")) {
        request = route.request().postDataJSON();
        body = { id: scoutId };
      } else if (url.includes(`/api/scouts/${scoutId}`)) body = { id: scoutId, status: "done", report };
      else if (url.includes("/moves?")) body = { total: 2, moves: [{ uci: "e2e4", san: "e4", count: 2, score: 0.5 }] };
      else if (url.endsWith("/api/analyse")) body = { lines: [{ move: "e2e4", san: "e4", cp: 30, pv: ["e2e4"], pvSan: ["e4"], depth: 18 }] };
      else if (url.includes("/bot")) body = { baseModel: "base-1500", job: { status: "running", kind: "ml.bot" } };
      await route.fulfill({ json: body });
    });
    await page.goto("/play");
    await page.getByRole("radio", { name: platform, exact: true }).click();
    await page.getByRole("textbox", { name: "Opponent’s username" }).fill("PreparedPlayer");
    await page.getByRole("button", { name: "Prepare this opponent" }).click();
    await expect(page.getByRole("heading", { name: "Play against PreparedPlayer" })).toBeVisible();
    expect(request.platform).toBe(platform === "Chess.com" ? "chesscom" : "lichess");
    expect(request.username).toBe("PreparedPlayer");
    expect(request.timeClass).toBe("rapid");
    await page.getByRole("radio", { name: "I have Black" }).click();
    await expect(page.getByText("Personal model training", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Play as black" })).toBeDisabled();
    await page.getByRole("combobox", { name: "Human model", exact: true }).selectOption("resnet");
    await page.getByRole("combobox", { name: "Playing style", exact: true }).selectOption("prepared");
    await page.getByRole("checkbox", { name: /Practise with a general model/ }).check();
    await page.getByRole("button", { name: "Play as black" }).click();
    await expect(page.getByText("You have black. PreparedPlayer has white. Engine hints start off. Tactical checks on.")).toBeVisible();
    await expect(page.getByRole("switch", { name: "Engine", exact: true })).toHaveAttribute("aria-checked", "false");
    await expect(page.getByRole("switch", { name: "Human view" })).toHaveAttribute("aria-checked", "false");
    await expect(page.getByRole("button", { name: "e4", exact: true })).toBeVisible();

    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath("rehearsal.png"), fullPage: true });
  });
}

test("a provider error keeps the selection form recoverable", async ({ page }) => {
  await page.route("**/api/me", (route) => route.fulfill({ json: { user: null } }));
  await page.route("**/api/scouts", (route) => route.fulfill({ status: 404, json: { error: "Player not found." } }));
  await page.goto("/play");
  await page.getByRole("textbox", { name: "Opponent’s username" }).fill("unknown");
  await page.getByRole("button", { name: "Prepare this opponent" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Player not found." })).toHaveText("Player not found.");
  await expect(page.getByRole("button", { name: "Prepare this opponent" })).toBeEnabled();
});

test("home and navigation expose the rehearsal room", async ({ page }, testInfo) => {
  await page.route("**/api/me", (route) => route.fulfill({ json: { user: null } }));
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Know the player");
  await page.screenshot({ path: testInfo.outputPath("home.png"), fullPage: true });
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Play opponent" }).click();
  await expect(page.getByRole("heading", { name: "Who are you preparing for?" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

test("switching to analysis cancels an opponent reply already in flight", async ({ page }) => {
  await page.route("**/api/**", async (route) => {
    const url = route.request().url();
    let body: unknown = {};
    if (url.endsWith("/api/me")) body = { user: null };
    else if (url.includes(`/api/scouts/${scoutId}`)) body = { id: scoutId, status: "done", report };
    else if (url.includes("/moves?")) body = { total: 1, moves: [{ uci: "e2e4", san: "e4", count: 1, score: 0.5 }] };
    else if (url.includes("/bot")) body = { baseModel: "base-1500", job: { status: "running", kind: "ml.bot" } };
    await route.fulfill({ json: body });
  });
  await page.route("**/models/base-1500.onnx", async (route) => {
    const response = await route.fetch();
    await new Promise((resolve) => setTimeout(resolve, 350));
    await route.fulfill({ response });
  });
  await page.goto(`/play?scout=${scoutId}&color=black`);
  await page.getByRole("combobox", { name: "Human model", exact: true }).selectOption("resnet");
  await page.getByRole("combobox", { name: "Playing style", exact: true }).selectOption("raw");
  await expect(page.getByRole("button", { name: "Play as black" })).toBeDisabled();
  await page.getByRole("checkbox", { name: /Practise with a general model/ }).check();
  await page.getByRole("button", { name: "Play as black" }).click();
  await expect(page.getByText("PreparedPlayer is thinking…")).toBeVisible();
  await page.getByRole("button", { name: "Analyse", exact: true }).click();
  // Let a pending neural reply resolve after switching to analysis.
  await page.waitForTimeout(500);
  await expect(page.getByRole("button", { name: "e4", exact: true })).toHaveCount(1);
  await expect(page.getByText("1.", { exact: true })).toHaveCount(0);
});

test("a scouting report opens the same player's rehearsal room", async ({ page }) => {
  await page.route("**/api/**", async (route) => {
    const url = route.request().url();
    const body = url.includes(`/api/scouts/${scoutId}`)
      ? { id: scoutId, status: "done", report }
      : url.includes("/bot")
        ? { baseModel: "base-1500", job: { status: "running", kind: "ml.bot" } }
        : { user: null };
    await route.fulfill({ json: body });
  });
  await page.goto(`/scout/${scoutId}?tab=training`);
  await page.getByRole("link", { name: "Play against PreparedPlayer" }).click();
  await expect(page).toHaveURL(new RegExp(`/play\\?scout=${scoutId}`));
  await expect(page.getByRole("heading", { name: "Play against PreparedPlayer" })).toBeVisible();
  const white = page.getByRole("radio", { name: "I have White" });
  await white.focus();
  await white.press("ArrowRight");
  await expect(page.getByRole("radio", { name: "I have Black" })).toHaveAttribute("aria-checked", "true");
});
