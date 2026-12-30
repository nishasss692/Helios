import type { TrackPoint } from "../types";

export type DistanceScaleMode = "linear" | "compressed";

export function scalePositionAu(
  posAu: [number, number, number],
  mode: DistanceScaleMode,
  sceneScale = 6,
): [number, number, number] {
  const [x, y, z] = posAu;
  if (mode === "linear") {
    return [x * sceneScale, z * sceneScale, -y * sceneScale];
  }
  const r = Math.hypot(x, y, z);
  if (r === 0) {
    return [0, 0, 0];
  }
  const compressedR = Math.sqrt(r) * sceneScale;
  const factor = compressedR / r;
  return [x * factor, z * factor, -y * factor];
}

export function scaleRadiusAu(
  rAu: number,
  mode: DistanceScaleMode,
  sceneScale = 6,
): number {
  if (rAu <= 0) return 0;
  return mode === "linear" ? rAu * sceneScale : Math.sqrt(rAu) * sceneScale;
}

export interface RiskVisual {
  level: "low" | "elevated" | "high";
  color: string;
  bg: string;
  label: string;
  icon: string;
}

export function riskColorAndLabel(risk: number): RiskVisual {
  if (risk >= 0.25) {
    return {
      level: "high",
      color: "#ef4444",
      bg: "rgba(239, 68, 68, 0.22)",
      label: "HIGH RISK",
      icon: "■",
    };
  }
  if (risk >= 0.05) {
    return {
      level: "elevated",
      color: "#f59e0b",
      bg: "rgba(245, 158, 11, 0.22)",
      label: "ELEVATED",
      icon: "▲",
    };
  }
  return {
    level: "low",
    color: "#22c55e",
    bg: "rgba(34, 197, 94, 0.18)",
    label: "LOW RISK",
    icon: "●",
  };
}

export function isTruthVisible(
  eventTimeIso: string,
  clockIso: string,
  revealTruth: boolean,
): boolean {
  if (revealTruth) return true;
  const evMs = Date.parse(eventTimeIso);
  const clkMs = Date.parse(clockIso);
  if (Number.isNaN(evMs) || Number.isNaN(clkMs)) return false;
  return evMs <= clkMs;
}

export function isHindsightEvent(
  eventTimeIso: string,
  clockIso: string,
): boolean {
  const evMs = Date.parse(eventTimeIso);
  const clkMs = Date.parse(clockIso);
  if (Number.isNaN(evMs) || Number.isNaN(clkMs)) return false;
  return evMs > clkMs;
}

export function formatUtc(iso: string | null | undefined): string {
  if (!iso) return "n/a";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toISOString().replace(".000Z", "Z");
}

export function findNearestIndex(timestamps: string[], targetIso: string): number {
  if (timestamps.length === 0) return 0;
  const targetMs = Date.parse(targetIso);
  if (Number.isNaN(targetMs)) return 0;
  let bestIdx = 0;
  let bestDiff = Math.abs(Date.parse(timestamps[0]) - targetMs);
  for (let i = 1; i < timestamps.length; i += 1) {
    const diff = Math.abs(Date.parse(timestamps[i]) - targetMs);
    if (diff < bestDiff) {
      bestDiff = diff;
      bestIdx = i;
    }
  }
  return bestIdx;
}

export function interpolatedRadiusAu(
  track: TrackPoint[],
  clockIso: string,
): { p05: number; p50: number; p95: number } | null {
  if (track.length === 0) return null;
  const targetMs = Date.parse(clockIso);
  const firstMs = Date.parse(track[0].time);
  if (targetMs <= firstMs) {
    return {
      p05: track[0].r_p05_au,
      p50: track[0].r_p50_au,
      p95: track[0].r_p95_au,
    };
  }
  const last = track[track.length - 1];
  if (targetMs >= Date.parse(last.time)) {
    return { p05: last.r_p05_au, p50: last.r_p50_au, p95: last.r_p95_au };
  }
  for (let i = 0; i < track.length - 1; i += 1) {
    const a = track[i];
    const b = track[i + 1];
    const aMs = Date.parse(a.time);
    const bMs = Date.parse(b.time);
    if (targetMs >= aMs && targetMs <= bMs) {
      const f = bMs === aMs ? 0 : (targetMs - aMs) / (bMs - aMs);
      return {
        p05: a.r_p05_au + f * (b.r_p05_au - a.r_p05_au),
        p50: a.r_p50_au + f * (b.r_p50_au - a.r_p50_au),
        p95: a.r_p95_au + f * (b.r_p95_au - a.r_p95_au),
      };
    }
  }
  return null;
}

export function detectWebGLSupport(): boolean {
  try {
    const canvas = document.createElement("canvas");
    return Boolean(canvas.getContext("webgl2") || canvas.getContext("webgl"));
  } catch {
    return false;
  }
}

export type QualityTier = "high" | "medium" | "low";

export function selectQualityTier(fps: number, reducedMotion = false): QualityTier {
  if (reducedMotion || fps < 30) return "low";
  if (fps < 50) return "medium";
  return "high";
}

export function formatBodyLabel(
  name: string,
  distanceAu: number | null | undefined,
  speedKms?: number | null,
): string {
  const distStr = distanceAu != null ? `${distanceAu.toFixed(2)} AU` : "n/a";
  if (speedKms != null) {
    return `${name.toUpperCase()} · ${distStr} · ${speedKms.toFixed(2)} km/s`;
  }
  return `${name.toUpperCase()} · ${distStr}`;
}

export function prefersReducedMotion(): boolean {
  try {
    return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches === true;
  } catch {
    return false;
  }
}
