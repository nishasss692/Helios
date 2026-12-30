# Twin Visual Self-Check & Figures

Comparison of the rebuilt `TwinView` (`docs/figures/twin-vs-reference.png` at `1920x1080` High quality, plus `ui-twin-webgl-desktop.png` at `1440x900` and `ui-twin-webgl-mobile.png` at `390x844`) against the target holographic aesthetic.

## What Matches
- **Composition**: Low-perspective holographic dais (`DaisPlatform`) with Sun centered, Earth in the lower-left foreground, and Mars on the right at the Day-1 clock (`2023-11-23T19:00Z`), using real ephemeris positions from `GET /bodies/state`.
- **Sun & Solar Wind**: Procedural fBm granulation + limb darkening shader (`SunShaderMesh`), corona glow, illustrative wireframe shell, and instanced outward solar-wind chevrons (explicitly marked `ILLUSTRATIVE` in the HUD legend).
- **Orbits & Planets**: Real 365-day Earth and 687-day Mars orbit paths from `GET /geometry` (`geometry_orbits.json` in demo mode), tick dots, X/Y/Z axis markers, textured Earth (day, clouds, specular, Fresnel atmosphere, Moon) and Mars (colour + bump), each wrapped in a wireframe hologram shell + 2 slow gyro rings.
- **HUD & Telemetry**: Self-hosted `@fontsource/rajdhani` and `@fontsource/jetbrains-mono` typography, `#4cc9f0` cyan / amber glass panels, `"SOLAR SYSTEM DIGITAL TWIN" / "REPLAY SIMULATION: SUN · EARTH · MARS"` title, SVG leader-line callouts (`SOL`, `EARTH`, `MARS`), `"SHOWCASE SCALE: NOT TO SCALE"` chip + `"True scale"` toggle, sparklines (`Light Time`, `SEP°`), `ORBITAL MECHANICS`, and `HELIOSPHERIC SENSORS`.
- **HELIOS Overlays**: Expanding CME cone (`p05`/`p50`/`p95` from `/ensembles/{id}/track`), ~500 instanced ensemble points, prior/posterior toggle, hit-probability label, and Earth–Mars risk-coloured link beam.
- **Self-Check Fixes Applied**:
  1. Aligned the default `"Cinematic"` camera azimuth relative to `earthPos` so Earth sits lower-left and Mars sits right without overlapping `SOL · THE SUN` or the bottom `REPLAY CLOCK` bar.
  2. Adjusted `SOL`, `EARTH`, and `MARS` callout offsets so leader-line cards do not collide at `1440x900` or `1920x1080`.
  3. Added a `max-width: 1680px` toolbar offset (`top: 102px`) so the wrapped topbar at `1440x900` does not cover the Twin toolbar.
  4. Fixed `.minimal-shell` mobile flex ordering and `.twin-backdrop` height (`340px`) at `<=960px`, hiding 3D `<Html>` callouts on narrow viewports where the stacked cards below display the same telemetry.

## What Intentionally Differs / Cannot Match
- **Deep-Space Backdrop (User Override)**: Per explicit user instruction, the background is an actual deep-space solar system starfield (`SolarSystemBackdrop.tsx`) rather than a control-room interior with photorealistic operators.
- **Procedural 2K-capped Textures**: Planet and cloud/bump textures are deterministic procedural/canvas textures (zero external network fetches, offline-safe, documented in `docs/ATTRIBUTION.md`) rather than copyrighted studio renders.
- **Live Data Fidelity**: All distances, speeds, CME parameters, sparklines, and hit probabilities are strictly computed by `core/` and served via `/bodies/state`, `/geometry`, `/cmes`, `/risk`, and `/ensembles`; no decorative or fake numbers are rendered.
