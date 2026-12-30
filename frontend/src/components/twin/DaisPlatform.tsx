import { Html } from "@react-three/drei";
import type { QualityTier } from "../../lib/helpers";

export function DaisPlatform({ quality: _quality }: { quality: QualityTier }) {
  const angleLabels: Array<{ deg: string; x: number; z: number }> = [
    { deg: "0°", x: 11.4, z: 0 },
    { deg: "90°", x: 0, z: -11.4 },
    { deg: "180°", x: -11.4, z: 0 },
    { deg: "270°", x: 0, z: 11.4 },
  ];

  return (
    <group position={[0, -0.05, 0]}>
      {/* Flat ecliptic polar reference grid (no table, no reflective floor) */}
      <polarGridHelper args={[11.2, 12, 4, 72, "#1e2d3d", "#132234"]} position={[0, 0, 0]} />

      {/* Degree ticks */}
      {angleLabels.map((a) => (
        <Html
          key={a.deg}
          position={[a.x, 0.08, a.z]}
          center
          style={{
            color: "#8b9bb0",
            fontSize: 9.5,
            fontFamily: "'JetBrains Mono', monospace",
            pointerEvents: "none",
          }}
        >
          {a.deg}
        </Html>
      ))}
    </group>
  );
}
