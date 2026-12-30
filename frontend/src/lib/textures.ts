import * as THREE from "three";

function makeRng(seedStart: number) {
  let seed = seedStart >>> 0;
  return () => {
    seed = (seed * 1664525 + 1013904223) >>> 0;
    return seed / 0xffffffff;
  };
}

export function createSunTexture(): THREE.CanvasTexture | null {
  try {
    const canvas = document.createElement("canvas");
    canvas.width = 512;
    canvas.height = 256;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;

    const grad = ctx.createLinearGradient(0, 0, 512, 256);
    grad.addColorStop(0, "#ff8c00");
    grad.addColorStop(0.5, "#ffb703");
    grad.addColorStop(1, "#f97316");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 512, 256);

    const rand = makeRng(42);
    // Solar granulation & active plages
    for (let i = 0; i < 650; i += 1) {
      const x = rand() * 512;
      const y = rand() * 256;
      const r = 3 + rand() * 14;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle =
        rand() > 0.45
          ? `rgba(254, 240, 138, ${0.12 + rand() * 0.25})`
          : `rgba(234, 88, 12, ${0.15 + rand() * 0.25})`;
      ctx.fill();
    }
    // Sunspots
    for (let i = 0; i < 14; i += 1) {
      const x = 40 + rand() * 432;
      const y = 50 + rand() * 156;
      const r = 3 + rand() * 7;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(124, 45, 18, 0.55)";
      ctx.fill();
    }

    const tex = new THREE.CanvasTexture(canvas);
    tex.wrapS = THREE.RepeatWrapping;
    return tex;
  } catch {
    return null;
  }
}

export function createEarthCloudsTexture(size = 512): THREE.CanvasTexture | null {
  try {
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size / 2;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const rand = makeRng(777);
    for (let i = 0; i < 240; i += 1) {
      const x = rand() * canvas.width;
      const y = (0.08 + rand() * 0.84) * canvas.height;
      const w = (12 + rand() * 44) * (size / 512);
      const h = (3 + rand() * 10) * (size / 512);
      ctx.beginPath();
      ctx.ellipse(x, y, w, h, (rand() - 0.5) * 0.5, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(255, 255, 255, ${0.18 + rand() * 0.35})`;
      ctx.fill();
    }
    const tex = new THREE.CanvasTexture(canvas);
    tex.wrapS = THREE.RepeatWrapping;
    return tex;
  } catch {
    return null;
  }
}

export function createMarsBumpTexture(size = 512): THREE.CanvasTexture | null {
  try {
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size / 2;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.fillStyle = "#808080";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    const rand = makeRng(909);
    for (let i = 0; i < 280; i += 1) {
      const x = rand() * canvas.width;
      const y = rand() * canvas.height;
      const r = (2 + rand() * 12) * (size / 512);
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle = rand() > 0.5 ? "rgba(210,210,210,0.35)" : "rgba(45,45,45,0.4)";
      ctx.fill();
    }
    const tex = new THREE.CanvasTexture(canvas);
    tex.wrapS = THREE.RepeatWrapping;
    return tex;
  } catch {
    return null;
  }
}

export function createEarthTexture(): THREE.CanvasTexture | null {
  try {
    const canvas = document.createElement("canvas");
    canvas.width = 512;
    canvas.height = 256;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;

    // Deep ocean
    const ocean = ctx.createLinearGradient(0, 0, 0, 256);
    ocean.addColorStop(0, "#0f3d7a");
    ocean.addColorStop(0.5, "#0b5394");
    ocean.addColorStop(1, "#0f3d7a");
    ctx.fillStyle = ocean;
    ctx.fillRect(0, 0, 512, 256);

    const rand = makeRng(101);
    // Continents (green/ochre clusters)
    for (let c = 0; c < 18; c += 1) {
      const cx = rand() * 512;
      const cy = 40 + rand() * 176;
      for (let b = 0; b < 14; b += 1) {
        const bx = cx + (rand() - 0.5) * 58;
        const by = cy + (rand() - 0.5) * 34;
        const r = 6 + rand() * 18;
        ctx.beginPath();
        ctx.arc(bx, by, r, 0, Math.PI * 2);
        ctx.fillStyle = rand() > 0.3 ? "rgba(34, 139, 94, 0.85)" : "rgba(180, 140, 78, 0.78)";
        ctx.fill();
      }
    }
    // Polar ice caps
    ctx.fillStyle = "rgba(241, 245, 249, 0.9)";
    ctx.fillRect(0, 0, 512, 18);
    ctx.fillRect(0, 238, 512, 18);

    // Swirling clouds
    for (let i = 0; i < 160; i += 1) {
      const x = rand() * 512;
      const y = 18 + rand() * 220;
      const w = 16 + rand() * 44;
      const h = 4 + rand() * 9;
      ctx.beginPath();
      ctx.ellipse(x, y, w, h, (rand() - 0.5) * 0.4, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(255, 255, 255, ${0.12 + rand() * 0.25})`;
      ctx.fill();
    }

    const tex = new THREE.CanvasTexture(canvas);
    tex.wrapS = THREE.RepeatWrapping;
    return tex;
  } catch {
    return null;
  }
}

export function createMarsTexture(): THREE.CanvasTexture | null {
  try {
    const canvas = document.createElement("canvas");
    canvas.width = 512;
    canvas.height = 256;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;

    ctx.fillStyle = "#b44b28";
    ctx.fillRect(0, 0, 512, 256);

    const rand = makeRng(202);
    // Basaltic dark plains & dust regions
    for (let i = 0; i < 220; i += 1) {
      const x = rand() * 512;
      const y = 16 + rand() * 224;
      const r = 6 + rand() * 24;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle =
        rand() > 0.5 ? "rgba(124, 45, 18, 0.35)" : "rgba(217, 119, 6, 0.25)";
      ctx.fill();
    }
    // Craters
    for (let i = 0; i < 55; i += 1) {
      const x = rand() * 512;
      const y = 24 + rand() * 208;
      const r = 2 + rand() * 6;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(69, 26, 3, 0.45)";
      ctx.lineWidth = 1.2;
      ctx.stroke();
    }
    // Polar caps
    ctx.fillStyle = "rgba(248, 250, 252, 0.78)";
    ctx.fillRect(0, 0, 512, 10);
    ctx.fillRect(0, 246, 512, 10);

    const tex = new THREE.CanvasTexture(canvas);
    tex.wrapS = THREE.RepeatWrapping;
    return tex;
  } catch {
    return null;
  }
}
