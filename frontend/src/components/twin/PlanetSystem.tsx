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
  const cageRef = useRef<THREE.Mesh>(null);
  const gyro1Ref = useRef<THREE.Mesh>(null);
  const gyro2Ref = useRef<THREE.Mesh>(null);

  const earthTex = useMemo(() => createEarthTexture(), []);
  const cloudsTex = useMemo(() => createEarthCloudsTexture(512), []);
  const fresnelUniforms = useMemo(() => ({ uColor: { value: new THREE.Color("#4cc9f0") } }), []);

  useFrame(({ clock }) => {
    if (reducedMotion) return;
    const t = clock.getElapsedTime();
    if (planetRef.current) planetRef.current.rotation.y = t * 0.25;
    if (cloudsRef.current) cloudsRef.current.rotation.y = t * 0.31;
    if (cageRef.current) cageRef.current.rotation.y = -t * 0.14;
    if (gyro1Ref.current) gyro1Ref.current.rotation.z = t * 0.22;
    if (gyro2Ref.current) gyro2Ref.current.rotation.x = -t * 0.18;
  });

  if (trueScale) {
    return (
      <mesh position={position}>
        <sphereGeometry args={[0.12, 12, 12]} />
        <meshBasicMaterial color="#4cc9f0" />
      </mesh>
    );
  }

  return (
    <group>
      <group position={position}>
        <mesh ref={planetRef}>
          <sphereGeometry args={[0.85, 36, 36]} />
          <meshPhongMaterial
            map={earthTex ?? undefined}
            color={earthTex ? "#ffffff" : "#0284c7"}
            specular={new THREE.Color("#38bdf8")}
            shininess={22}
          />
        </mesh>
        {/* Clouds layer */}
        <mesh ref={cloudsRef}>
          <sphereGeometry args={[0.875, 32, 32]} />
          <meshStandardMaterial
            map={cloudsTex ?? undefined}
            transparent
            opacity={0.75}
            depthWrite={false}
          />
        </mesh>
        {/* Fresnel atmosphere */}
        <mesh>
          <sphereGeometry args={[0.94, 32, 32]} />
          <shaderMaterial
            uniforms={fresnelUniforms}
            vertexShader={FRESNEL_VERTEX}
            fragmentShader={FRESNEL_FRAGMENT}
            transparent
            depthWrite={false}
          />
        </mesh>
        {/* Thin hologram wireframe shell + 2 slow gyro rings */}
        <mesh ref={cageRef}>
          <sphereGeometry args={[1.18, 16, 12]} />
          <meshBasicMaterial color="#4cc9f0" wireframe transparent opacity={0.25} />
        </mesh>
        <mesh ref={gyro1Ref} rotation={[Math.PI / 2.2, 0.15, 0]}>
          <torusGeometry args={[1.3, 0.014, 8, 56]} />
          <meshBasicMaterial color="#4cc9f0" transparent opacity={0.55} />
        </mesh>
        <mesh ref={gyro2Ref} rotation={[0.4, Math.PI / 3, 0]}>
          <torusGeometry args={[1.25, 0.011, 8, 56]} />
          <meshBasicMaterial color="#7dd3fc" transparent opacity={0.38} />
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
  const cageRef = useRef<THREE.Mesh>(null);
  const gyro1Ref = useRef<THREE.Mesh>(null);
  const gyro2Ref = useRef<THREE.Mesh>(null);

  const marsTex = useMemo(() => createMarsTexture(), []);
  const marsBump = useMemo(() => createMarsBumpTexture(512), []);

  useFrame(({ clock }) => {
    if (reducedMotion) return;
    const t = clock.getElapsedTime();
    if (planetRef.current) planetRef.current.rotation.y = t * 0.22;
    if (cageRef.current) cageRef.current.rotation.y = t * 0.14;
    if (gyro1Ref.current) gyro1Ref.current.rotation.z = -t * 0.2;
    if (gyro2Ref.current) gyro2Ref.current.rotation.y = t * 0.16;
  });

  if (trueScale) {
    return (
      <mesh position={position}>
        <sphereGeometry args={[0.11, 12, 12]} />
        <meshBasicMaterial color="#fb923c" />
      </mesh>
    );
  }

  return (
    <group position={position}>
      <mesh ref={planetRef}>
        <sphereGeometry args={[0.72, 36, 36]} />
        <meshStandardMaterial
          map={marsTex ?? undefined}
          bumpMap={marsBump ?? undefined}
          bumpScale={0.03}
          color={marsTex ? "#ffffff" : "#e11d48"}
          roughness={0.82}
        />
      </mesh>
      <mesh>
        <sphereGeometry args={[0.78, 24, 24]} />
        <meshBasicMaterial color="#fb923c" transparent opacity={0.16} depthWrite={false} />
      </mesh>
      <mesh ref={cageRef}>
        <sphereGeometry args={[1.05, 16, 12]} />
        <meshBasicMaterial color="#fb923c" wireframe transparent opacity={0.28} />
      </mesh>
      <mesh ref={gyro1Ref} rotation={[Math.PI / 2.3, -0.15, 0]}>
        <torusGeometry args={[1.16, 0.014, 8, 56]} />
        <meshBasicMaterial color="#fb923c" transparent opacity={0.5} />
      </mesh>
      <mesh ref={gyro2Ref} rotation={[0.35, Math.PI / 4, 0]}>
        <torusGeometry args={[1.12, 0.011, 8, 56]} />
        <meshBasicMaterial color="#fdba74" transparent opacity={0.35} />
      </mesh>
    </group>
  );
}
