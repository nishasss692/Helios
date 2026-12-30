import { Html } from "@react-three/drei";
import type { QualityTier } from "../../lib/helpers";

export function DaisPlatform({ quality: _quality }: { quality: QualityTier }) {
  const angleLabels: Array<{ deg: string; x: number; z: number }> = [
    { deg: "0°", x: 11.2, z: 0 },
    { deg: "90°", x: 0, z: -11.2 },
    { deg: "180°", x: -11.2, z: 0 },
    { deg: "270°", x: 0, z: 11.2 },
  ];

  return (
    <group position={[0, -0.05, 0]}>
      {/* Softened flat ecliptic polar reference grid so orbit paths & link beam lead */}
      <polarGridHelper args={[11.2, 12, 4, 72, "#111c29", "#0c1520"]} position={[0, 0, 0]} />

      {/* Degree ticks pinned to outer ecliptic ring with crisp badge padding */}
      {angleLabels.map((a) => (
        <Html
          key={a.deg}
          position={[a.x, 0.05, a.z]}
          center
          style={{
            color: "#8b9bb0",
            background: "#0b121c",
            border: "1px solid #1e2d3d",
            borderRadius: 2,
            padding: "1px 4px",
            fontSize: 9,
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
