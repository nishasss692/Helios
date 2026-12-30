# Asset & Font Attribution

All assets used in the HELIOS frontend are self-hosted or procedurally generated offline with zero external network dependencies.

## 3D Textures & Shaders
- **Sun (`SunShaderMesh.tsx`)**: Procedural GLSL fBm granulation and limb-darkening shader authored in-repo (MIT / project-owned).
- **Earth & Mars (`frontend/src/lib/textures.ts`)**: Procedural HTML5 `<canvas>` day, cloud, colour, and bump textures synthesized deterministically in-repo (MIT / project-owned; no third-party planetary imagery required).

## Self-Hosted Fonts
- **Rajdhani** (`@fontsource/rajdhani`, 500 & 700): SIL Open Font License 1.1 (`https://github.com/fontsource/font-files`).
- **JetBrains Mono** (`@fontsource/jetbrains-mono`, 400 & 700): SIL Open Font License 1.1 (`https://github.com/fontsource/font-files`).
