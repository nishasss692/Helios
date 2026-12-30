import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import {
  createEarthCloudsTexture,
  createEarthTexture,
  createMarsBumpTexture,
  createMarsTexture,
} from "../../lib/textures";

const FRESNEL_VERTEX = /* glsl */ `
  varying vec3 vNormal;
  varying vec3 vViewDir;
  void main() {
    vec4 mvPos = modelViewMatrix * vec4(position, 1.0);
    vNormal = normalize(normalMatrix * normal);
    vViewDir = normalize(-mvPos.xyz);
    gl_Position = projectionMatrix * mvPos;
  }
`;

const FRESNEL_FRAGMENT = /* glsl */ `
  uniform vec3 uColor;
  varying vec3 vNormal;
  varying vec3 vViewDir;
  void main() {
    float f = pow(1.0 - max(dot(vNormal, vViewDir), 0.0), 2.5);
    gl_FragColor = vec4(uColor, f * 0.65);
  }
`;

export function EarthPlanetSystem({
  position,
  moonPos,
  trueScale,
  reducedMotion,
}: {
  position: [number, number, number];
  moonPos: [number, number, number] | null;
  trueScale: boolean;
  reducedMotion: boolean;
}) {
  const planetRef = useRef<THREE.Mesh>(null);
  const cloudsRef = useRef<THREE.Mesh>(null);
  const pulseRef = useRef<THREE.Mesh>(null);

  const earthTex = useMemo(() => createEarthTexture(), []);
  const cloudsTex = useMemo(() => createEarthCloudsTexture(512), []);
  const fresnelUniforms = useMemo(() => ({ uColor: { value: new THREE.Color("#00c8e6") } }), []);

  useFrame(({ clock }) => {
    if (reducedMotion) return;
    const t = clock.getElapsedTime();
    if (planetRef.current) planetRef.current.rotation.y = t * 0.28;
    if (cloudsRef.current) cloudsRef.current.rotation.y = t * 0.34;
    if (pulseRef.current) {
      const s = 1 + 0.045 * Math.sin(t * 1.8);
      pulseRef.current.scale.setScalar(s);
    }
  });

  if (trueScale) {
    return (
      <mesh position={position}>
        <sphereGeometry args={[0.12, 12, 12]} />
        <meshBasicMaterial color="#00c8e6" />
      </mesh>
    );
  }

  return (
    <group>
      {/* Earth axial tilt 23.4 deg */}
      <group position={position} rotation={[0, 0, (23.4 * Math.PI) / 180]}>
        <mesh ref={planetRef}>
          <sphereGeometry args={[0.85, 36, 36]} />
          <meshStandardMaterial
            map={earthTex ?? undefined}
            color={earthTex ? "#ffffff" : "#0284c7"}
            roughness={0.62}
            metalness={0.08}
          />
        </mesh>
        {/* Clouds layer */}
        <mesh ref={cloudsRef}>
          <sphereGeometry args={[0.875, 32, 32]} />
          <meshStandardMaterial
            map={cloudsTex ?? undefined}
            transparent
            opacity={0.72}
            depthWrite={false}
          />
        </mesh>
        {/* Crisp thin atmosphere rim */}
        <mesh>
          <sphereGeometry args={[0.92, 32, 32]} />
          <shaderMaterial
            uniforms={fresnelUniforms}
            vertexShader={FRESNEL_VERTEX}
            fragmentShader={FRESNEL_FRAGMENT}
            transparent
            depthWrite={false}
          />
        </mesh>
        {/* Calm pulsing instrument telemetry ring */}
        <mesh ref={pulseRef} rotation={[Math.PI / 2, 0, 0]}>
          <ringGeometry args={[1.14, 1.17, 64]} />
          <meshBasicMaterial color="#00c8e6" transparent opacity={0.45} side={THREE.DoubleSide} />
        </mesh>
      </group>
      {moonPos && (
        <mesh position={moonPos}>
          <sphereGeometry args={[0.13, 14, 14]} />
          <meshStandardMaterial color="#cbd5e1" roughness={0.9} />
        </mesh>
      )}
    </group>
  );
}

export function MarsPlanetSystem({
  position,
  trueScale,
  reducedMotion,
}: {
  position: [number, number, number];
  trueScale: boolean;
  reducedMotion: boolean;
}) {
  const planetRef = useRef<THREE.Mesh>(null);
  const pulseRef = useRef<THREE.Mesh>(null);

  const marsTex = useMemo(() => createMarsTexture(), []);
  const marsBump = useMemo(() => createMarsBumpTexture(512), []);

  useFrame(({ clock }) => {
    if (reducedMotion) return;
    const t = clock.getElapsedTime();
    if (planetRef.current) planetRef.current.rotation.y = t * 0.24;
    if (pulseRef.current) {
      const s = 1 + 0.045 * Math.sin(t * 1.8 + 1.2);
      pulseRef.current.scale.setScalar(s);
    }
  });

  if (trueScale) {
    return (
      <mesh position={position}>
        <sphereGeometry args={[0.11, 12, 12]} />
        <meshBasicMaterial color="#f59e0b" />
      </mesh>
    );
  }

  return (
    /* Mars axial tilt 25.2 deg */
    <group position={position} rotation={[0, 0, (25.2 * Math.PI) / 180]}>
      <mesh ref={planetRef}>
        <sphereGeometry args={[0.72, 36, 36]} />
        <meshStandardMaterial
          map={marsTex ?? undefined}
          bumpMap={marsBump ?? undefined}
          bumpScale={0.03}
          color={marsTex ? "#ffffff" : "#e11d48"}
          roughness={0.84}
        />
      </mesh>
      <mesh ref={pulseRef} rotation={[Math.PI / 2, 0, 0]}>
        <ringGeometry args={[0.98, 1.01, 64]} />
        <meshBasicMaterial color="#f59e0b" transparent opacity={0.45} side={THREE.DoubleSide} />
      </mesh>
    </group>
  );
}
