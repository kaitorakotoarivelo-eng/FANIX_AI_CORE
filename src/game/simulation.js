import { sellComponents } from "./economy.js";

const RECIPES = {
  mine: { duration: 4, run(state) { state.inventory.ore += 2; } },
  furnace: { duration: 6, run(state) { if (state.inventory.ore < 3) return false; state.inventory.ore -= 3; state.inventory.metal += 2; } },
  press: { duration: 5, run(state) { if (state.inventory.metal < 2) return false; state.inventory.metal -= 2; state.inventory.parts += 1; } }
};

export function stepSimulation(state, seconds = 1) {
  if (state.paused) return state;
  for (let tick = 0; tick < seconds * state.speed; tick += 1) {
    state.elapsedSeconds += 1;
    for (const building of state.buildings) {
      if (!building.active) continue;
      const recipe = RECIPES[building.type];
      if (!recipe) continue;
      building.progress += 1;
      if (building.progress >= recipe.duration) {
        const produced = recipe.run(state);
        if (produced !== false) building.progress = 0;
        else building.progress = recipe.duration;
      }
    }
    if (state.elapsedSeconds % 10 === 0) sellComponents(state);
    const hasFurnace = state.buildings.some((b) => b.type === "furnace");
    const hasPress = state.buildings.some((b) => b.type === "press");
    if (hasFurnace && hasPress && !state.contractRewarded) {
      state.money += 25_000;
      state.contractRewarded = true;
      state.notifications.unshift("Contrat initial terminé : bonus de ¥25 000.");
      state.notifications.length = Math.min(state.notifications.length, 4);
    }
  }
  return state;
}

export function getProductionRate(state) {
  const presses = state.buildings.filter((b) => b.type === "press").length;
  return Math.round((presses * 60) / RECIPES.press.duration);
}
