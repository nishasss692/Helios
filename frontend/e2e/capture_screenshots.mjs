import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "@playwright/test";

const outDir = path.resolve(import.meta.dirname, "../../docs/figures");
fs.mkdirSync(outDir, { recursive: true });

const serverProc = spawn("node", ["e2e/serve_dist.mjs"], {
  cwd: path.resolve(import.meta.dirname, ".."),
  stdio: "ignore",
});

await new Promise((r) => setTimeout(r, 1000));

async function captureSuite() {
  const browser = await chromium.launch({
    headless: true,
    args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"],
  });
  try {
    for (const [vpName, vp] of [
      ["desktop", { width: 1440, height: 900 }],
      ["mobile", { width: 390, height: 844 }],
    ]) {
      const context = await browser.newContext({ viewport: vp });
      const page = await context.newPage();
      await page.goto("http://127.0.0.1:4173/");
      await page.waitForSelector('[aria-label="Heliocentric Twin"]');
      await page.waitForTimeout(800);
      await page.screenshot({ path: path.join(outDir, `ui-twin-webgl-${vpName}.png`), fullPage: true });

      // Force 2D SVG fallback
      await page.getByRole("button", { name: "2D", exact: true }).click();
      await page.waitForTimeout(200);
      await page.screenshot({ path: path.join(outDir, `ui-twin-svg-${vpName}.png`), fullPage: true });

      // Timeline (at 2023-11-25T06:30Z)
      await page.getByRole("tab", { name: "Timeline" }).click();
      await page.getByRole("button", { name: /2023-11-25T06:30Z/i }).click();
      await page.waitForTimeout(200);
      await page.screenshot({ path: path.join(outDir, `ui-timeline-${vpName}.png`), fullPage: true });

      // Agent Console (with drawer open)
      await page.getByRole("tab", { name: "Agent Console" }).click();
      await page.locator("button[title^='Provenance:']").first().click();
      await page.waitForTimeout(200);
      await page.screenshot({ path: path.join(outDir, `ui-console-${vpName}.png`), fullPage: true });

      // Plan & Approval
      await page.getByRole("tab", { name: "Plan & Approval" }).click();
      await page.waitForTimeout(200);
      await page.screenshot({ path: path.join(outDir, `ui-approval-${vpName}.png`), fullPage: true });

      // Results
      await page.getByRole("tab", { name: "Results" }).click();
      await page.waitForTimeout(200);
      await page.screenshot({ path: path.join(outDir, `ui-results-${vpName}.png`), fullPage: true });

      await context.close();
    }
  } finally {
    await browser.close();
    serverProc.kill();
  }
}

await captureSuite();
console.log("Captured all UI screenshots to", outDir);
