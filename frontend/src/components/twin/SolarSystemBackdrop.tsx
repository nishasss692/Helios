import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";

export function SolarSystemBackdrop({
  reducedMotion,
  count = 1400,
}: {
  reducedMotion: boolean;
  count?: number;
}) {
  const starRef = useRef<THREE.Points>(null);

  const { positions, colors } = useMemo(() => {
    const pos = new Float32Array(count * 3);
    const col = new Float32Array(count * 3);
    const palette = [
      new THREE.Color("#e0f2fe"),
      new THREE.Color("#fef3c7"),
      new THREE.Color("#c4b5fd"),
      new THREE.Color("#93c5fd"),
    ];
    let seed = 1337;
    const next = () => {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      return seed / 0xffffffff;
    };
    for (let i = 0; i < count; i += 1) {
      // Concentrate ~35% of stars along a subtle galactic plane band
      const inBand = i % 3 === 0;
      const r = 36 + next() * 44;
      const theta = next() * Math.PI * 2;
      const phi = inBand
        ? Math.PI / 2 + (next() - 0.5) * 0.38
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
      starRef.current.rotation.y += delta * 0.004;
    }
  });

  return (
    <group>
      <points ref={starRef}>
        <bufferGeometry>
          <bufferAttribute attach="attributes-position" count={count} array={positions} itemSize={3} />
          <bufferAttribute attach="attributes-color" count={count} array={colors} itemSize={3} />
        </bufferGeometry>
        <pointsMaterial size={0.16} vertexColors transparent opacity={0.85} sizeAttenuation />
      </points>
      {/* Subtle ecliptic galactic dust halo */}
      <mesh rotation={[Math.PI / 2.2, 0.15, 0]}>
        <torusGeometry args={[34, 6.5, 12, 64]} />
        <meshBasicMaterial color="#1e1b4b" transparent opacity={0.08} depthWrite={false} side={THREE.DoubleSide} />
      </mesh>
    </group>
  );
}
