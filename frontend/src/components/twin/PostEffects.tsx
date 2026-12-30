import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo } from "react";
import * as THREE from "three";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { ShaderPass } from "three/examples/jsm/postprocessing/ShaderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import type { QualityTier } from "../../lib/helpers";

const VignetteShader = {
  uniforms: {
    tDiffuse: { value: null },
    darkness: { value: 0.42 },
  },
  vertexShader: /* glsl */ `
    varying vec2 vUv;
    void main() {
      vUv = uv;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
    }
  `,
  fragmentShader: /* glsl */ `
    uniform sampler2D tDiffuse;
    uniform float darkness;
    varying vec2 vUv;
    void main() {
      vec4 tex = texture2D(tDiffuse, vUv);
      vec2 dist = vUv - 0.5;
      float vig = smoothstep(0.85, 0.25, dot(dist, dist) * (1.0 + darkness));
      gl_FragColor = vec4(tex.rgb * mix(0.68, 1.0, vig), tex.a);
    }
  `,
};

export function PostEffects({ quality }: { quality: QualityTier }) {
  const { gl, scene, camera, size } = useThree();

  const composer = useMemo(() => {
    if (quality === "low") return null;
    gl.toneMapping = THREE.ACESFilmicToneMapping;
    gl.toneMappingExposure = 1.08;
    const comp = new EffectComposer(gl);
    comp.addPass(new RenderPass(scene, camera));
    const bloom = new UnrealBloomPass(
      new THREE.Vector2(size.width, size.height),
      quality === "high" ? 0.36 : 0.22,
      0.55,
      0.72,
    );
    comp.addPass(bloom);
    comp.addPass(new ShaderPass(VignetteShader));
    comp.addPass(new OutputPass());
    return comp;
  }, [gl, scene, camera, quality, size.width, size.height]);

  useEffect(() => {
    if (composer) {
      composer.setSize(size.width, size.height);
    }
    return () => {
      composer?.dispose();
    };
  }, [composer, size.width, size.height]);

  useFrame(() => {
    if (composer) {
      composer.render();
    }
  }, 1);

  return null;
}
