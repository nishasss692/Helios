import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";

export function SolarSystemBackdrop({
  reducedMotion,
  count = 1600,
}: {
  reducedMotion: boolean;
  count?: number;
}) {
  const starRef = useRef<THREE.Points>(null);

  const { positions, colors } = useMemo(() => {
    const pos = new Float32Array(count * 3);
    const col = new Float32Array(count * 3);
    const palette = [
      new THREE.Color("#e6edf3"),
      new THREE.Color("#cbd5e1"),
      new THREE.Color("#94a3b8"),
      new THREE.Color("#fde68a"),
    ];
    let seed = 1337;
    const next = () => {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      return seed / 0xffffffff;
    };
    for (let i = 0; i < count; i += 1) {
      const inBand = i % 3 === 0;
      const r = 38 + next() * 52;
      const theta = next() * Math.PI * 2;
      const phi = inBand
        ? Math.PI / 2 + (next() - 0.5) * 0.34
        : Math.acos(2 * next() - 1);
      pos[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      pos[i * 3 + 1] = r * Math.cos(phi);
      pos[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta);
      const c = palette[i % palette.length];
      col[i * 3] = c.r;
      col[i * 3 + 1] = c.g;
      col[i * 3 + 2] = c.b;
    }
    return { positions: pos, colors: col };
  }, [count]);

  useFrame((_, delta) => {
    if (!reducedMotion && starRef.current) {
      starRef.current.rotation.y += delta * 0.0025;
    }
  });

  return (
    <group>
      <points ref={starRef}>
        <bufferGeometry>
          <bufferAttribute attach="attributes-position" count={count} array={positions} itemSize={3} />
          <bufferAttribute attach="attributes-color" count={count} array={colors} itemSize={3} />
        </bufferGeometry>
        <pointsMaterial size={0.11} vertexColors transparent opacity={0.85} sizeAttenuation />
      </points>
      {/* Subtle dark navy-slate Milky Way band */}
      <mesh rotation={[Math.PI / 2.25, 0.18, 0]}>
        <torusGeometry args={[38, 7.5, 10, 64]} />
        <meshBasicMaterial color="#0c1629" transparent opacity={0.14} depthWrite={false} side={THREE.DoubleSide} />
      </mesh>
    </group>
  );
}
