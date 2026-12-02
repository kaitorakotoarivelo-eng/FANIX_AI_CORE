import { BUILDINGS, GRID_HEIGHT, GRID_WIDTH } from "./state.js";

const TILE_W = 54;
const TILE_H = 28;

function polygon(ctx, points, fill, stroke = "rgba(8,18,25,.55)") {
  ctx.beginPath();
  points.forEach(([x, y], index) => index ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
  ctx.closePath();
  ctx.fillStyle = fill;
  ctx.fill();
  ctx.strokeStyle = stroke;
  ctx.lineWidth = 1;
  ctx.stroke();
}

export function gridToScreen(x, y, originX, originY) {
  return { x: originX + (x - y) * TILE_W / 2, y: originY + (x + y) * TILE_H / 2 };
}

export function screenToGrid(px, py, originX, originY) {
  // The isometric tile's logical point is its top vertex; the visible diamond
  // is centered half a tile lower, so compensate before applying the inverse.
  const dx = (px - originX) / (TILE_W / 2);
  const dy = (py - originY - TILE_H / 2) / (TILE_H / 2);
  return { x: Math.floor((dx + dy) / 2), y: Math.floor((dy - dx) / 2) };
}

function drawBuilding(ctx, building, originX, originY, selected) {
  const point = gridToScreen(building.x, building.y, originX, originY);
  const x = point.x;
  const y = point.y - 25;
  const def = BUILDINGS[building.type];
  const w = 34;
  const h = 20;
  const top = [[x, y - h], [x + w, y - h / 2], [x, y], [x - w, y - h / 2]];
  polygon(ctx, [[x - w, y - h / 2], [x, y], [x, y + 25], [x - w, y + 5]], "#344a55");
  polygon(ctx, [[x, y], [x + w, y - h / 2], [x + w, y + 5], [x, y + 25]], "#253a46");
  polygon(ctx, top, def.color);
  ctx.fillStyle = "#10202a";
  ctx.fillRect(x - 5, y - 19, 10, 13);
  ctx.fillStyle = "#b9e9e4";
  ctx.fillRect(x - 3, y - 17, 6, 8);
  ctx.fillStyle = "#dce9ec";
  ctx.font = "700 8px Inter, sans-serif";
  ctx.textAlign = "center";
  ctx.fillText(def.label, x, y + 39);
  ctx.fillStyle = "rgba(3,10,15,.6)";
  ctx.fillRect(x - 16, y + 43, 32, 3);
  ctx.fillStyle = building.progress > 0 ? "#48d3c2" : "#8ba2ad";
  ctx.fillRect(x - 16, y + 43, 32 * Math.min(1, building.progress / ({ mine: 4, furnace: 6, press: 5 }[building.type] || 1)), 3);
  if (selected) {
    ctx.strokeStyle = "#5de4df";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.ellipse(x, y + 10, 42, 19, 0, 0, Math.PI * 2);
    ctx.stroke();
  }
}

export function renderFactory(canvas, state, hoverCell = null) {
  const rect = canvas.getBoundingClientRect();
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const width = Math.max(1, Math.floor(rect.width * dpr));
  const height = Math.max(1, Math.floor(rect.height * dpr));
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, rect.width, rect.height);
  const originX = rect.width / 2;
  const originY = Math.max(40, rect.height * .24);
  for (let sum = 0; sum < GRID_WIDTH + GRID_HEIGHT; sum += 1) {
    for (let x = 0; x < GRID_WIDTH; x += 1) {
      const y = sum - x;
      if (y < 0 || y >= GRID_HEIGHT) continue;
      const point = gridToScreen(x, y, originX, originY);
      const points = [[point.x, point.y], [point.x + TILE_W / 2, point.y + TILE_H / 2], [point.x, point.y + TILE_H], [point.x - TILE_W / 2, point.y + TILE_H / 2]];
      const occupied = state.buildings.some((b) => b.x === x && b.y === y);
      const isHover = hoverCell?.x === x && hoverCell?.y === y;
      const fill = isHover ? (occupied ? "#46515a" : "#28535a") : ((x + y) % 2 ? "#1b303a" : "#203640");
      polygon(ctx, points, fill, occupied ? "#3c6269" : "#2c4851");
      if (!occupied && (x + y) % 3 === 0) {
        ctx.fillStyle = "#58736f";
        ctx.globalAlpha = .35;
        ctx.fillRect(point.x - 1, point.y + 12, 2, 2);
        ctx.globalAlpha = 1;
      }
    }
  }
  for (const building of state.buildings) {
    drawBuilding(ctx, building, originX, originY, building.id === state.selectedBuildingId);
  }
  ctx.fillStyle = "rgba(126,174,184,.7)";
  ctx.font = "9px Inter, sans-serif";
  ctx.textAlign = "left";
  ctx.fillText("TERRAIN INDUSTRIEL · RONGCHENG", 14, rect.height - 18);
}
