import { Html, Line } from "@react-three/drei";
import { useMemo } from "react";
import { scalePositionAu, type DistanceScaleMode } from "../../lib/helpers";
import type { GeometrySeries } from "../../types";

export function OrbitRings({
  geometryOrbits,
  fallbackEarth,
  fallbackMars,
  scaleMode,
}: {
  geometryOrbits?: { earth: GeometrySeries; mars: GeometrySeries };
  fallbackEarth: GeometrySeries;
  fallbackMars: GeometrySeries;
  scaleMode: DistanceScaleMode;
}) {
  const earthSource = geometryOrbits?.earth ?? fallbackEarth;
  const marsSource = geometryOrbits?.mars ?? fallbackMars;

  const earthPts = useMemo(
    () => (earthSource.positions_au.earth ?? []).map((p) => scalePositionAu(p, scaleMode)),
    [earthSource.positions_au.earth, scaleMode],
  );
  const marsPts = useMemo(
    () => (marsSource.positions_au.mars ?? []).map((p) => scalePositionAu(p, scaleMode)),
    [marsSource.positions_au.mars, scaleMode],
  );

  // Tick dots along real orbits
  const earthTicks = useMemo(
    () => earthPts.filter((_, i) => i % Math.max(1, Math.floor(earthPts.length / 16)) === 0),
    [earthPts],
  );
  const marsTicks = useMemo(
    () => marsPts.filter((_, i) => i % Math.max(1, Math.floor(marsPts.length / 24)) === 0),
    [marsPts],
  );

  // Faint concentric decorative ellipses around the Sun (ILLUSTRATIVE)
  const decoRing1 = useMemo(() => {
    const r = scaleMode === "linear" ? 2.4 : Math.sqrt(0.4) * 6;
    return Array.from({ length: 65 }, (_, i) => {
      const a = (i / 64) * Math.PI * 2;
      return [Math.cos(a) * r, 0, Math.sin(a) * r] as [number, number, number];
    });
  }, [scaleMode]);

  const decoRing2 = useMemo(() => {
    const r = scaleMode === "linear" ? 4.2 : Math.sqrt(0.72) * 6;
    return Array.from({ length: 65 }, (_, i) => {
      const a = (i / 64) * Math.PI * 2;
      return [Math.cos(a) * r, 0, Math.sin(a) * r] as [number, number, number];
    });
  }, [scaleMode]);

  return (
    <group>
      {earthPts.length > 1 && (
        <Line points={earthPts} color="#00c8e6" lineWidth={1.15} transparent opacity={0.68} />
      )}
      {marsPts.length > 1 && (
        <Line points={marsPts} color="#b45309" lineWidth={1.1} transparent opacity={0.65} />
      )}

      {/* Faint decorative inner ellipses (ILLUSTRATIVE) */}
      <Line points={decoRing1} color="#00c8e6" lineWidth={0.85} transparent opacity={0.18} />
      <Line points={decoRing2} color="#f59e0b" lineWidth={0.85} transparent opacity={0.16} />

      {/* Tick dots on real orbits */}
      {earthTicks.map((pt, i) => (
        <mesh key={`et-${i}`} position={pt}>
          <sphereGeometry args={[0.045, 8, 8]} />
          <meshBasicMaterial color="#4cc9f0" transparent opacity={0.85} />
        </mesh>
      ))}
      {marsTicks.map((pt, i) => (
        <mesh key={`mt-${i}`} position={pt}>
          <sphereGeometry args={[0.045, 8, 8]} />
          <meshBasicMaterial color="#fb923c" transparent opacity={0.85} />
        </mesh>
      ))}

      {/* Small X/Y/Z axis markers at ecliptic crossings */}
      {[
        { label: "X", pos: [scaleMode === "linear" ? 6 : 6, 0.1, 0] as [number, number, number] },
        { label: "Y", pos: [0, 0.1, scaleMode === "linear" ? -6 : -6] as [number, number, number] },
        { label: "Z", pos: [0, 2.6, 0] as [number, number, number] },
      ].map((ax) => (
        <Html
          key={ax.label}
          position={ax.pos}
          center
          style={{
            color: "#4cc9f0",
            fontSize: 9,
            fontFamily: "'JetBrains Mono', monospace",
            opacity: 0.65,
            pointerEvents: "none",
          }}
        >
          {ax.label}
        </Html>
      ))}
    </group>
  );
}
