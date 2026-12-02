export const GRID_WIDTH = 12;
export const GRID_HEIGHT = 10;
export const SAVE_VERSION = 1;

export const BUILDINGS = {
  mine: { id: "mine", name: "Mine de surface", cost: 0, label: "MINE", color: "#c58b45", recipe: "2 minerai / 4 s" },
  furnace: { id: "furnace", name: "Four industriel", cost: 35_000, label: "FOUR", color: "#dc8750", recipe: "3 minerai → 2 métal / 6 s" },
  press: { id: "press", name: "Presse mécanique", cost: 55_000, label: "PRESSE", color: "#6f8fd0", recipe: "2 métal → 1 composant / 5 s" }
};

export function createInitialState() {
  return {
    version: SAVE_VERSION,
    money: 150_000,
    inventory: { ore: 10, metal: 0, parts: 0 },
    buildings: [{ id: "building-1", type: "mine", x: 2, y: 3, progress: 0, active: true }],
    nextBuildingId: 2,
    elapsedSeconds: 0,
    speed: 1,
    paused: false,
    selectedBuild: "furnace",
    selectedBuildingId: "building-1",
    contractRewarded: false,
    lastSale: 0,
    totalPartsSold: 0,
    notifications: []
  };
}

export function isInsideGrid(x, y) {
  return Number.isInteger(x) && Number.isInteger(y) && x >= 0 && y >= 0 && x < GRID_WIDTH && y < GRID_HEIGHT;
}

export function getBuildingAt(state, x, y) {
  return state.buildings.find((building) => building.x === x && building.y === y) ?? null;
}

export function validateSave(data) {
  if (!data || data.version !== SAVE_VERSION) return false;
  if (!Number.isFinite(data.money) || data.money < 0) return false;
  if (!data.inventory || !["ore", "metal", "parts"].every((key) => Number.isFinite(data.inventory[key]) && data.inventory[key] >= 0)) return false;
  if (!Array.isArray(data.buildings) || data.buildings.length > GRID_WIDTH * GRID_HEIGHT) return false;
  const occupied = new Set();
  for (const building of data.buildings) {
    if (!building || !BUILDINGS[building.type] || !isInsideGrid(building.x, building.y)) return false;
    const key = `${building.x},${building.y}`;
    if (occupied.has(key)) return false;
    occupied.add(key);
  }
  return true;
}
