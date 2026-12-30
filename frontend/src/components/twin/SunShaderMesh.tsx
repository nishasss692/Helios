import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";

const SUN_VERTEX = /* glsl */ `
  varying vec3 vNormal;
  varying vec3 vWorldPos;
  varying vec3 vObjPos;
  void main() {
    vObjPos = position;
    vNormal = normalize(normalMatrix * normal);
    vec4 wp = modelMatrix * vec4(position, 1.0);
    vWorldPos = wp.xyz;
    gl_Position = projectionMatrix * viewMatrix * wp;
  }
`;

const SUN_FRAGMENT = /* glsl */ `
  uniform float uTime;
  varying vec3 vNormal;
  varying vec3 vObjPos;

  float hash(vec3 p) {
    p = fract(p * 0.3183099 + 0.1);
    p *= 17.0;
    return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
  }

  float noise(vec3 x) {
    vec3 i = floor(x);
    vec3 f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(
      mix(mix(hash(i + vec3(0,0,0)), hash(i + vec3(1,0,0)), f.x),
          mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
      mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x),
          mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y), f.z
    );
  }

  float fbm(vec3 p) {
    float v = 0.0;
    float a = 0.5;
    for (int i = 0; i < 4; i++) {
      v += a * noise(p);
      p *= 2.05;
      a *= 0.5;
    }
    return v;
  }

  void main() {
    vec3 p = normalize(vObjPos) * 5.2 + vec3(uTime * 0.07, uTime * 0.04, 0.0);
    float g = fbm(p);
    float g2 = fbm(p * 2.1 - vec3(0.0, uTime * 0.05, 0.0));
    float cell = mix(g, g2, 0.45);
    float mu = clamp(dot(normalize(vNormal), vec3(0.0, 0.0, 1.0)), 0.0, 1.0);
    float limb = pow(mu, 0.55);
    vec3 hot = vec3(1.0, 0.68, 0.0);     // #FFAE00 golden convection peaks
    vec3 mid = vec3(0.85, 0.33, 0.04);   // #D9530A deep orange-amber
    vec3 edge = vec3(0.45, 0.11, 0.01);  // dark limb
    vec3 col = mix(edge, mix(mid, hot, smoothstep(0.30, 0.76, cell)), limb);
    gl_FragColor = vec4(col, 1.0);
  }
`;

export function SunShaderMesh({
  radius = 1.85,
  reducedMotion,
}: {
  radius?: number;
  reducedMotion: boolean;
}) {
  const uniforms = useMemo(() => ({ uTime: { value: 0 } }), []);
  const sunMeshRef = useRef<THREE.Mesh>(null);
  const coronaRef = useRef<THREE.Mesh>(null);
  const shellRef = useRef<THREE.Mesh>(null);
  const chevronRef = useRef<THREE.InstancedMesh>(null);
  const dummy = useMemo(() => new THREE.Object3D(), []);

  const chevronCount = 18;
  const chevronSeeds = useMemo(
    () =>
      Array.from({ length: chevronCount }, (_, i) => ({
        angle: (i / chevronCount) * Math.PI * 2,
        y: ((i % 3) - 1) * 0.35,
        phase: (i * 0.31) % 1,
      })),
    [],
  );

  useFrame(({ clock }) => {
    const t = reducedMotion ? 0 : clock.getElapsedTime();
    uniforms.uTime.value = t;
    if (!reducedMotion && sunMeshRef.current) {
      sunMeshRef.current.rotation.y = t * 0.06;
    }
    if (!reducedMotion && coronaRef.current) {
      coronaRef.current.scale.setScalar(1 + Math.sin(t * 1.8) * 0.035);
    }
    if (!reducedMotion && shellRef.current) {
      shellRef.current.rotation.y = t * 0.08;
    }
    if (chevronRef.current) {
      chevronSeeds.forEach((c, idx) => {
        const dist = radius * 1.32 + ((t * 0.5 + c.phase) % 1) * 1.5;
        dummy.position.set(Math.cos(c.angle) * dist, c.y, Math.sin(c.angle) * dist);
        dummy.rotation.set(0, -c.angle + Math.PI / 2, Math.PI / 2);
        dummy.scale.setScalar(0.58);
        dummy.updateMatrix();
        chevronRef.current!.setMatrixAt(idx, dummy.matrix);
      });
      chevronRef.current.instanceMatrix.needsUpdate = true;
    }
  });

  return (
    <group position={[0, 0.15, 0]}>
      {/* fBm granulation + limb darkening Sun */}
      <mesh ref={sunMeshRef}>
        <sphereGeometry args={[radius, 48, 48]} />
        <shaderMaterial
          uniforms={uniforms}
          vertexShader={SUN_VERTEX}
          fragmentShader={SUN_FRAGMENT}
        />
      </mesh>

      {/* Corona glow */}
      <mesh ref={coronaRef}>
        <sphereGeometry args={[radius * 1.28, 32, 32]} />
        <meshBasicMaterial color="#fb923c" transparent opacity={0.22} depthWrite={false} />
      </mesh>

      {/* Thin translucent wireframe shell (ILLUSTRATIVE) */}
      <mesh ref={shellRef}>
        <icosahedronGeometry args={[radius * 1.12, 2]} />
        <meshBasicMaterial color="#fbbf24" wireframe transparent opacity={0.22} />
      </mesh>
      {/* Flat ecliptic rim ring for Top-down readability */}
      <mesh rotation={[Math.PI / 2, 0, 0]}>
        <ringGeometry args={[radius * 1.28, radius * 1.33, 64]} />
        <meshBasicMaterial color="#f59e0b" transparent opacity={0.55} side={2} />
      </mesh>

      {/* Instanced solar-wind chevrons streaming outward (ILLUSTRATIVE) */}
      <instancedMesh ref={chevronRef} args={[undefined, undefined, chevronCount]}>
        <coneGeometry args={[0.075, 0.2, 4]} />
        <meshBasicMaterial color="#fbbf24" transparent opacity={0.75} />
      </instancedMesh>
    </group>
  );
}
