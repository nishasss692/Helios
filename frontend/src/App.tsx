import { OrbitControls } from "@react-three/drei";
import { Canvas } from "@react-three/fiber";

// Placeholder scene. Person B: replace with ephemeris-driven positions from GET /api/geometry,
// CME shell + instanced ensemble points, and risk-coloured Earth->probe links (see src/twin3d/README.md).
function Body({ x, r, color }: { x: number; r: number; color: string }) {
  return (
    <mesh position={[x, 0, 0]}>
      <sphereGeometry args={[r, 32, 32]} />
      <meshStandardMaterial color={color} emissive={color} emissiveIntensity={0.15} />
    </mesh>
  );
}

export default function App() {
  return (
    <div style={{ height: "100vh", color: "#cfd8ff", fontFamily: "system-ui" }}>
      <div style={{ position: "absolute", zIndex: 1, padding: 12 }}>
        HELIOS (scaffold). Missions and jobs are synthetic; link-risk weights are heuristic.
      </div>
      <Canvas camera={{ position: [0, 6, 14], fov: 50 }}>
        <ambientLight intensity={0.4} />
        <pointLight position={[0, 0, 0]} intensity={60} />
        <Body x={0} r={1.2} color="#ffb703" />
        <Body x={5} r={0.4} color="#4cc9f0" />
        <Body x={7.6} r={0.3} color="#e76f51" />
        <OrbitControls />
      </Canvas>
    </div>
  );
}
