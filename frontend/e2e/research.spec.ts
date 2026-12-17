import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";

const shots = path.resolve(import.meta.dirname, "../../docs/screenshots");
const snap = (page: Page, name: string) => page.screenshot({ path: path.join(shots, name), fullPage: true });

test("home explains the lab and every page carries the risk notice", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Research and risk lab", level: 1 })).toBeVisible();
  await expect(page.getByRole("note", { name: "Risk notice" })).toContainText("Not financial advice");
  await expect(page.getByRole("heading", { name: "Strategy hypotheses" })).toBeVisible();
  await snap(page, "01-home.png");
});

test("data quality report shows what was rejected and the gaps that were left unfilled", async ({ page }) => {
  await page.goto("/data");
  await page.getByRole("button", { name: "Load sample with known defects" }).click();
  await expect(page.getByRole("heading", { name: /Quality report: SYNTH-DIRTY/ })).toBeVisible();
  // The demo already imported this exact file, so the import is skipped by SHA-256 but audited again.
  await expect(page.getByRole("status")).toContainText("already loaded (source 2); a new quality run was recorded");
  await expect(page.getByText("Rows rejected").locator("..")).toContainText("10");
  await expect(page.getByRole("cell", { name: "impossible_ohlc" }).first()).toBeVisible();
  await expect(page.getByRole("cell", { name: "conflicting_duplicate" }).first()).toBeVisible();
  await snap(page, "02-data-quality.png");
});

test("a rejected upload explains why", async ({ page }) => {
  await page.goto("/data");
  const form = page.getByRole("form", { name: "Upload a CSV" });
  await form.getByLabel("Symbol").fill("BADFILE");
  await form.locator('input[type="file"]').setInputFiles({ name: "bad.csv", mimeType: "text/csv", buffer: Buffer.from("timestamp,open,high,low,close\n2024-01-02,1,2,0.5,1.5\n") });
  await form.getByRole("button", { name: "Validate and import" }).click();
  await expect(page.getByRole("alert")).toContainText(/missing columns?.*volume/i);
});

test("the demo run shows results next to buy and hold, with costs, warnings and checks", async ({ page }) => {
  await page.goto("/runs");
  await page.getByRole("link", { name: "Run 1", exact: true }).click();
  await expect(page.getByRole("heading", { name: /Run 1: sma_cross on SYNTH-A 1d/ })).toBeVisible();
  const ret = page.locator("li", { hasText: "Total return" }).first();
  await expect(ret).toContainText("203.52%");
  await expect(ret).toContainText("Buy and hold: 291.95%");
  await expect(page.locator("li", { hasText: "Max drawdown" }).first()).toContainText("-17.21%");
  await expect(page.getByText(/Only 16 trades/)).toBeVisible();
  await expect(page.getByRole("img", { name: /Equity of the strategy and of buy and hold/ })).toBeVisible();
  await expect(page.getByText(/Chronological split \(research run \d+\)/)).toBeVisible();
  await snap(page, "03-run-detail.png");
});

test("the assistant cites saved results and refuses advice", async ({ page }) => {
  await page.goto("/runs/1");
  await page.getByRole("button", { name: "What was the max drawdown?" }).click();
  await expect(page.getByRole("list", { name: "Sources" })).toContainText("research.metrics");
  await expect(page.getByText(/-17\.21%/).last()).toBeVisible();
  await page.getByRole("button", { name: "Should I buy it?" }).click();
  await expect(page.getByText("Not available")).toBeVisible();
  await page.getByRole("heading", { name: "Ask about this run" }).scrollIntoViewIfNeeded();
  await snap(page, "04-assistant.png");
});

test("a report can be generated and downloaded", async ({ page }) => {
  await page.goto("/runs/1");
  await page.getByRole("button", { name: "Generate report" }).click();
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Download Markdown" }).click()]);
  const text = readFileSync((await download.path())!, "utf8");
  expect(text).toMatch(/not financial advice/i);
  expect(text).toContain("203.52%");
});

test("a new backtest with a stop and risk-based sizing saves and opens", async ({ page }) => {
  await page.goto("/backtest");
  await page.getByRole("combobox", { name: "Data" }).selectOption("SYNTH-A|1d");
  await page.getByLabel("Strategy").selectOption("breakout");
  await page.getByLabel("Sizing").selectOption("risk_per_trade");
  await page.getByLabel("Stop loss (% below entry)").fill("6");
  await page.getByRole("button", { name: "Run backtest" }).click();
  await expect(page).toHaveURL(/\/runs\/\d+$/);
  await expect(page.getByRole("heading", { name: /breakout on SYNTH-A/ })).toBeVisible();
  await expect(page.getByText("1.0% of equity at risk per trade")).toBeVisible();
  await snap(page, "05-new-backtest.png");
});

test("run detail is usable on a phone @mobile", async ({ page }) => {
  await page.goto("/runs/1");
  await expect(page.getByRole("heading", { name: /Run 1/ })).toBeVisible();
  // Charts size themselves after first paint (ResizeObserver), so wait for the layout to settle.
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth))
    .toBeLessThanOrEqual(1);
  // Charts must fit their card (cards clip, so page overflow alone would not catch it).
  for (const chart of await page.locator(".chart svg[role=img]").all()) {
    const [svg, card] = await Promise.all([chart.boundingBox(), chart.locator("xpath=ancestor::*[contains(@class,'card')][1]").boundingBox()]);
    expect(svg!.x + svg!.width).toBeLessThanOrEqual(card!.x + card!.width);
  }
  await snap(page, "06-mobile-run.png");
});
