import { describe, expect, it } from "vitest";
import {
  formatBodyLabel,
  interpolatedRadiusAu,
  isHindsightEvent,
  isTruthVisible,
  riskColorAndLabel,
  scalePositionAu,
  scaleRadiusAu,
  selectQualityTier,
} from "./helpers";

describe("distance scaling helpers", () => {
  it("scales linearly in linear mode", () => {
    expect(scalePositionAu([1, 0, 0], "linear", 6)).toEqual([6, 0, -0]);
    expect(scaleRadiusAu(1.5, "linear", 6)).toBeCloseTo(9.0);
  });

  it("compresses radial distance with sqrt in compressed mode", () => {
    const pos = scalePositionAu([4, 0, 0], "compressed", 6);
    expect(pos[0]).toBeCloseTo(12); // sqrt(4) * 6
    expect(scaleRadiusAu(4, "compressed", 6)).toBeCloseTo(12);
    expect(scalePositionAu([0, 0, 0], "compressed", 6)).toEqual([0, 0, 0]);
  });

  it("preserves monotonic ordering in compressed mode", () => {
    const radii = [0.05, 0.25, 0.72, 1.0, 1.52, 2.4];
    const scaled = radii.map((r) => scaleRadiusAu(r, "compressed", 6));
    for (let i = 1; i < scaled.length; i += 1) {
      expect(scaled[i]).toBeGreaterThan(scaled[i - 1]);
    }
    const vecs = radii.map((r) => scalePositionAu([r * 0.6, r * 0.8, 0], "compressed", 6));
    const norms = vecs.map(([x, , z]) => Math.hypot(x, z));
    for (let i = 1; i < norms.length; i += 1) {
      expect(norms[i]).toBeGreaterThan(norms[i - 1]);
    }
  });
});

describe("label formatting and quality-tier selection", () => {
  it("formats body labels with distance and optional speed, or unavailable", () => {
    expect(formatBodyLabel("EARTH", 0.987, 29.97)).toBe("EARTH · 0.99 AU · 29.97 km/s");
    expect(formatBodyLabel("MARS", 1.653, null)).toBe("MARS · 1.65 AU");
    expect(formatBodyLabel("SOL", null, undefined)).toBe("SOL · n/a");
  });

  it("selects quality tier from FPS and reduced-motion preference", () => {
    expect(selectQualityTier(60, false)).toBe("high");
    expect(selectQualityTier(50, false)).toBe("high");
    expect(selectQualityTier(45, false)).toBe("medium");
    expect(selectQualityTier(22, false)).toBe("low");
    expect(selectQualityTier(60, true)).toBe("low");
  });
});

describe("riskColorAndLabel thresholds", () => {
  it("returns low, elevated, and high with non-colour icons and labels", () => {
    const low = riskColorAndLabel(0.01);
    expect(low.level).toBe("low");
    expect(low.label).toBe("LOW RISK");
    expect(low.icon).toBe("●");

    const elev = riskColorAndLabel(0.12);
    expect(elev.level).toBe("elevated");
    expect(elev.label).toBe("ELEVATED");
    expect(elev.icon).toBe("▲");

    const high = riskColorAndLabel(0.45);
    expect(high.level).toBe("high");
    expect(high.label).toBe("HIGH RISK");
    expect(high.icon).toBe("■");
  });
});

describe("as_of truth hiding and hindsight", () => {
  const shockTime = "2023-11-25T07:59:00+00:00";
  const priorClock = "2023-11-23T19:00:00+00:00";
  const afterClock = "2023-11-25T09:00:00+00:00";

  it("hides future observed events unless revealTruth is true", () => {
    expect(isTruthVisible(shockTime, priorClock, false)).toBe(false);
    expect(isTruthVisible(shockTime, priorClock, true)).toBe(true);
    expect(isTruthVisible(shockTime, afterClock, false)).toBe(true);
  });

  it("flags hindsight when event_time is after clock", () => {
    expect(isHindsightEvent(shockTime, priorClock)).toBe(true);
    expect(isHindsightEvent(shockTime, afterClock)).toBe(false);
  });
});

describe("interpolatedRadiusAu", () => {
  it("interpolates p05/p50/p95 between track points", () => {
    const track = [
      { t_h: 0, time: "2023-11-23T00:00:00Z", r_p05_au: 0.1, r_p50_au: 0.2, r_p95_au: 0.3 },
      { t_h: 2, time: "2023-11-23T02:00:00Z", r_p05_au: 0.3, r_p50_au: 0.6, r_p95_au: 0.9 },
    ];
    const mid = interpolatedRadiusAu(track, "2023-11-23T01:00:00Z");
    expect(mid?.p05).toBeCloseTo(0.2);
    expect(mid?.p50).toBeCloseTo(0.4);
    expect(mid?.p95).toBeCloseTo(0.6);
  });
});
