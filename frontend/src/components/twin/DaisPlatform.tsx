import { Html, MeshReflectorMaterial } from "@react-three/drei";
import type { QualityTier } from "../../lib/helpers";

export function DaisPlatform({ quality }: { quality: QualityTier }) {
  const angleLabels: Array<{ deg: string; x: number; z: number }> = [
    { deg: "0°", x: 11.4, z: 0 },
    { deg: "90°", x: 0, z: -11.4 },
    { deg: "180°", x: -11.4, z: 0 },
    { deg: "270°", x: 0, z: 11.4 },
  ];

  return (
    <group position={[0, -1.9, 0]}>
      {/* Tiered dark-metal dais */}
      <mesh position={[0, -0.55, 0]}>
        <cylinderGeometry args={[12.8, 13.6, 0.75, 72]} />
        <meshStandardMaterial color="#0b1220" metalness={0.85} roughness={0.28} />
      </mesh>
      <mesh position={[0, -0.12, 0]}>
        <cylinderGeometry args={[12.3, 12.6, 0.22, 72]} />
        <meshStandardMaterial color="#111a2e" metalness={0.8} roughness={0.3} />
      </mesh>

      {/* Reflective floor on High quality only; crisp dark disc on Medium/Low */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.01, 0]}>
        <circleGeometry args={[12.15, 72]} />
        {quality === "high" ? (
          <MeshReflectorMaterial
            blur={[220, 80]}
            resolution={512}
            mixBlur={0.9}
            mixStrength={18}
            roughness={0.65}
            depthScale={1.0}
            color="#060d1a"
            metalness={0.65}
            mirror={0.35}
          />
        ) : (
          <meshStandardMaterial color="#060d1a" metalness={0.7} roughness={0.28} />
        )}
      </mesh>

      {/* Glowing #4cc9f0 cyan inner trim */}
      <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, 0.05, 0]}>
        <torusGeometry args={[12.15, 0.04, 12, 84]} />
        <meshBasicMaterial color="#4cc9f0" transparent opacity={0.78} />
      </mesh>
      <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, 0.03, 0]}>
        <torusGeometry args={[12.45, 0.22, 16, 84]} />
        <meshStandardMaterial color="#1e293b" metalness={0.88} roughness={0.22} />
      </mesh>

      {/* Polar & Cartesian faint grid floor */}
      <polarGridHelper args={[12.0, 12, 6, 72, "#1e3a5f", "#4cc9f0"]} position={[0, 0.025, 0]} />
      <gridHelper args={[16, 16, "#164e63", "#0b192c"]} position={[0, 0.02, 0]} />

      {/* Angle labels (0 / 90 / 180 / 270) */}
      {angleLabels.map((a) => (
        <Html
          key={a.deg}
          position={[a.x, 0.14, a.z]}
          center
          style={{
            color: "#4cc9f0",
            fontSize: 9.5,
            fontFamily: "'JetBrains Mono', monospace",
            opacity: 0.72,
            pointerEvents: "none",
          }}
        >
          {a.deg}
        </Html>
      ))}
    </group>
  );
}
