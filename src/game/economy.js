import { BUILDINGS, getBuildingAt, isInsideGrid } from "./state.js";

export const COMPONENT_SELL_PRICE = 1_250;

export function canBuild(state, type, x, y) {
  const definition = BUILDINGS[type];
  return Boolean(definition && type !== "mine" && isInsideGrid(x, y) && !getBuildingAt(state, x, y) && state.money >= definition.cost);
}

export function buildAt(state, type, x, y) {
  if (!canBuild(state, type, x, y)) return { ok: false, reason: "Case occupée, emplacement invalide ou fonds insuffisants." };
  const definition = BUILDINGS[type];
  const building = { id: `building-${state.nextBuildingId++}`, type, x, y, progress: 0, active: true };
  state.money -= definition.cost;
  state.buildings.push(building);
  state.selectedBuildingId = building.id;
  if (type === "furnace" || type === "press") {
    state.notifications.unshift(`${definition.name} installé.`);
    state.notifications.length = Math.min(state.notifications.length, 4);
  }
  return { ok: true, building };
}

export function sellComponents(state) {
  const quantity = Math.floor(state.inventory.parts);
  if (quantity <= 0) return 0;
  const revenue = quantity * COMPONENT_SELL_PRICE;
  state.inventory.parts -= quantity;
  state.money += revenue;
  state.totalPartsSold += quantity;
  state.lastSale = revenue;
  state.notifications.unshift(`Expédition : ${quantity} composants vendus pour ¥${revenue.toLocaleString("fr-FR")}.`);
  state.notifications.length = Math.min(state.notifications.length, 4);
  return revenue;
}
