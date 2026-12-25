import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import clock1 from "../public/demo-data/clock_1.json";
import clock2 from "../public/demo-data/clock_2.json";
import geometryEarth from "../public/demo-data/geometry_earth.json";
import geometryMars from "../public/demo-data/geometry_mars.json";
import manifest from "../public/demo-data/manifest.json";
import results from "../public/demo-data/results.json";
import toolCalls from "../public/demo-data/tool_calls.json";
import App from "./App";
import type { DemoDataSet } from "./lib/api";

function loadExportedDemoData(): DemoDataSet {
  return {
    manifest: manifest as DemoDataSet["manifest"],
    clock1: clock1 as unknown as DemoDataSet["clock1"],
    clock2: clock2 as unknown as DemoDataSet["clock2"],
    geometryEarth: geometryEarth.geometry as unknown as DemoDataSet["geometryEarth"],
    geometryMars: geometryMars.geometry as unknown as DemoDataSet["geometryMars"],
    results: results as DemoDataSet["results"],
    toolCalls: toolCalls as unknown as DemoDataSet["toolCalls"],
  };
}

afterEach(() => {
  cleanup();
});

describe("HELIOS Day-1 demo smoke test", () => {
  it("loads Day-1 data and walks scrubber from 2023-11-23T19:00Z to 2023-11-25T06:30Z", async () => {
    const demoData = loadExportedDemoData();
    render(<App initialData={demoData} />);

    // Banner is always visible with mode and initial clock
    const banner = screen.getByRole("banner");
    expect(banner.textContent).toContain("Synthetic jobs. Heuristic risk weights.");
    expect(banner.textContent).toContain("Mode: latency");
    expect(banner.textContent).toContain("2023-11-23T19:00:00Z");

    // Twin view renders (2D SVG fallback in jsdom without WebGL)
    expect(screen.getByLabelText("Heliocentric Twin")).toBeTruthy();

    // Switch to Timeline and walk scrubber to 2023-11-25T06:30Z
    fireEvent.click(screen.getByRole("tab", { name: "Timeline" }));
    expect(screen.getByText(/future shock\(s\) hidden/i)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /2023-11-25T06:30Z/i }));
    await waitFor(() => {
      expect(screen.getByRole("banner").textContent).toContain("2023-11-25T06:30:00Z");
    });

    // Toggle Reveal truth (hindsight) and verify hindsight flag
    fireEvent.click(screen.getByLabelText(/Reveal truth \(hindsight\)/i));
    expect(screen.getAllByText(/HINDSIGHT — AFTER CLOCK/i).length).toBeGreaterThan(0);

    // Agent Console: inspect brief and open tool call drawer
    fireEvent.click(screen.getByRole("tab", { name: "Agent Console" }));
    expect(screen.getByText(/Red Team Table/i)).toBeTruthy();
    const tcButtons = screen.getAllByTitle(/Provenance:/i);
    expect(tcButtons.length).toBeGreaterThan(0);
    fireEvent.click(tcButtons[0]);
    await waitFor(() => {
      expect(screen.getByLabelText("Tool Call Provenance Drawer")).toBeTruthy();
    });

    // Plan & Approval: verify agents-cannot-approve note
    fireEvent.click(screen.getByRole("tab", { name: "Plan & Approval" }));
    expect(screen.getByText(/Agents cannot approve plans/i)).toBeTruthy();

    // Results: verify no 2024 final result message and limitations
    fireEvent.click(screen.getByRole("tab", { name: "Results" }));
    expect(screen.getByText(/No final 2024/i)).toBeTruthy();
    expect(screen.getByText(/Known Limitations/i)).toBeTruthy();
  });
});
