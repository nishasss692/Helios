import { expect, test } from "@playwright/test";

test("Day-1 demo e2e: Twin -> Timeline scrub -> Agent Console -> Plan & Approval -> Results", async ({
  page,
}) => {
  await page.goto("/");

  // 1. Twin view & always-visible banner
  const banner = page.getByRole("banner");
  await expect(banner).toContainText("Synthetic jobs. Heuristic risk weights.");
  await expect(banner).toContainText("Mode: latency");
  await expect(banner).toContainText("2023-11-23T19:00:00Z");
  await expect(page.getByLabel("Heliocentric Twin")).toBeVisible();

  // Measure Twin FPS with 500 instanced points
  const fps = await page.evaluate(
    () =>
      new Promise<number>((resolve) => {
        let frames = 0;
        const start = performance.now();
        function step() {
          frames += 1;
          const elapsed = performance.now() - start;
          if (elapsed >= 600) {
            resolve(Math.round((frames / elapsed) * 1000));
          } else {
            requestAnimationFrame(step);
          }
        }
        requestAnimationFrame(step);
      }),
  );
  console.log(`TWIN_HEADLESS_FPS=${fps}`);
  expect(fps).toBeGreaterThan(0);

  // 2. Timeline: scrub from 2023-11-23T19:00Z to 2023-11-25T06:30Z
  await page.getByRole("tab", { name: "Timeline" }).click();
  await expect(banner).toBeVisible();
  await expect(page.getByText(/future shock\(s\) hidden/i)).toBeVisible();
  await expect(page.getByText("2023-11-25T07:59:00-IPS-001")).toHaveCount(0);

  await page.getByRole("button", { name: /2023-11-25T06:30Z/i }).click();
  await expect(banner).toContainText("2023-11-25T06:30:00Z");

  // Real shock still hidden before reveal truth
  await expect(page.getByText("2023-11-25T07:59:00-IPS-001")).toHaveCount(0);

  // Reveal truth -> marked as hindsight
  await page.getByLabel(/Reveal truth \(hindsight\)/i).check();
  await expect(page.getByText("2023-11-25T07:59:00-IPS-001").first()).toBeVisible();
  await expect(page.getByText(/HINDSIGHT — AFTER CLOCK/i).first()).toBeVisible();

  // 3. Agent Console: banner visible, every brief number opens tool call drawer
  await page.getByRole("tab", { name: "Agent Console" }).click();
  await expect(banner).toBeVisible();
  const tcButtons = page.locator("button[title^='Provenance:']");
  const count = await tcButtons.count();
  expect(count).toBeGreaterThan(0);
  for (let i = 0; i < count; i += 1) {
    await tcButtons.nth(i).click();
    await expect(page.getByLabel("Tool Call Provenance Drawer")).toBeVisible();
  }

  // 4. Plan & Approval: banner visible, token NOT in localStorage or URL
  await page.getByRole("tab", { name: "Plan & Approval" }).click();
  await expect(banner).toBeVisible();
  await expect(page.getByText(/Agents cannot approve plans/i)).toBeVisible();
  const secretToken = "e2e-memory-only-token-xyz";
  await page.getByLabel(/Approver Token/i).fill(secretToken);
  const storageValues = await page.evaluate(() => JSON.stringify(window.localStorage));
  expect(storageValues).not.toContain(secretToken);
  expect(page.url()).not.toContain(secretToken);

  // 5. Results: banner visible, limitations & no 2024
  await page.getByRole("tab", { name: "Results" }).click();
  await expect(banner).toBeVisible();
  await expect(page.getByText(/No final 2024/i)).toBeVisible();
  await expect(page.getByText(/Known Limitations/i)).toBeVisible();
});
