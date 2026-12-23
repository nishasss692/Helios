# UI Screenshots & Visual QA Log

Screenshots in this directory (`ui-*.png`) were captured from the built `VITE_DEMO_MODE=1` bundle at desktop (`1440x900`) and mobile (`390x844`) viewports using Playwright Chromium (`frontend/e2e/capture_screenshots.mjs`), for both 3D WebGL and 2D SVG fallback modes.

## Visual Problems Found & Fixed

1. **Blank 3D WebGL canvas in offline/headless render (`ui-twin-webgl-desktop.png`, `ui-twin-webgl-mobile.png`):**
   - *Cause:* `@react-three/drei`'s `<Text>` component fetched a remote font (`troika-three-text` CDN) without a `<Suspense>` boundary, causing the R3F scene to suspend/fail to paint offline, and `<Canvas>` lacked `preserveDrawingBuffer: true` for screenshot capture.
   - *Fix:* Replaced `<Text>` with offline `<Html>` labels from `@react-three/drei` in `frontend/src/components/TwinView.tsx` and enabled `gl={{ preserveDrawingBuffer: true, antialias: true }}` on `<Canvas>`. Verified Sun, Earth, Mars, Earth–Mars link, CME `p05`/`p50`/`p95` cones, and 500 instanced points render cleanly.
2. **Mobile horizontal overflow on Agent Console with Tool Call Drawer open (`ui-console-mobile.png`):**
   - *Cause:* `gridTemplateColumns: drawerTc ? "1fr 380px" : "1fr"` forced a two-column layout on a `390px` viewport, overflowing horizontally.
   - *Fix:* Switched to responsive `gridTemplateColumns: drawerTc ? "repeat(auto-fit, minmax(300px, 1fr))" : "1fr"` with `minWidth: 0` on the main column in `frontend/src/components/AgentConsoleView.tsx` so the drawer stacks cleanly below the brief on mobile.
3. **Timeline scrubber timestamp collision on mobile (`ui-timeline-mobile.png`):**
   - *Cause:* Three full ISO timestamps (`start`, `mid`, `end`) in a non-wrapping flex row collided on `390px` screens.
   - *Fix:* Added `flexWrap: "wrap"`, `gap: 8`, and kept start/end labels in `frontend/src/components/TimelineView.tsx`.
4. **2D SVG fallback missing ensemble scatter points (`ui-twin-svg-desktop.png`):**
   - *Cause:* `TwinSvgFallback` rendered the `p05`/`p50`/`p95` CME cones, planets, and link, but omitted the ~500 ensemble points.
   - *Fix:* Added deterministic polar scatter rendering of `points` inside `TwinSvgFallback` in `frontend/src/components/TwinView.tsx`.
