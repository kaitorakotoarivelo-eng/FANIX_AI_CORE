import "./styles.css";
import { BUILDINGS, createInitialState, getBuildingAt, GRID_HEIGHT, GRID_WIDTH } from "./game/state.js";
import { buildAt } from "./game/economy.js";
import { getProductionRate, stepSimulation } from "./game/simulation.js";
import { loadGame, saveGame } from "./game/storage.js";
import { renderFactory, screenToGrid } from "./game/render.js";

let state = createInitialState();
let hoverCell = null;
let lastFrame = performance.now();
let accumulator = 0;
const STEP_MS = 1000;
const canvas = document.querySelector("#factory-canvas");
const notice = document.querySelector("#notice");

function money(value) {
  return `¥ ${Math.floor(value).toLocaleString("fr-FR")}`;
}
function notify(message) {
  notice.textContent = message;
}
function updateUI() {
  document.querySelector("#money-value").textContent = money(state.money);
  document.querySelector("#production-value").innerHTML = `${getProductionRate(state)} <small>unités/min</small>`;
  document.querySelector("#ore-value").innerHTML = `${state.inventory.ore} <small>minerai</small>`;
  document.querySelector("#metal-value").textContent = `${state.inventory.metal} métal · ${state.inventory.parts} composants`;
  document.querySelector("#flow-ore").textContent = state.inventory.ore;
  document.querySelector("#flow-metal").textContent = state.inventory.metal;
  document.querySelector("#flow-parts").textContent = state.inventory.parts;
  document.querySelector("#machine-count").textContent = `${state.buildings.length} machine(s) installée(s)`;
  const gameMinutes = 8 * 60 + state.elapsedSeconds * 12;
  const day = Math.floor(gameMinutes / 1440) + 1;
  const clock = gameMinutes % 1440;
  const hour = Math.floor(clock / 60);
  const minute = clock % 60;
  document.querySelector("#day-label").textContent = `JOUR ${day} · ${String(hour).padStart(2,"0")}:${String(minute).padStart(2,"0")}`;
  document.querySelector("#status-text").textContent = state.paused ? "SIMULATION EN PAUSE" : "USINE EN ACTIVITÉ";
  document.querySelector("#pause-btn").innerHTML = state.paused ? "▶ <span>Reprendre</span>" : "Ⅱ <span>Pause</span>";
  document.querySelector("#objective-furnace").textContent = state.buildings.some((b) => b.type === "furnace") ? "✓" : "○";
  document.querySelector("#objective-press").textContent = state.buildings.some((b) => b.type === "press") ? "✓" : "○";
  document.querySelector("#objective-furnace").classList.toggle("done", state.buildings.some((b) => b.type === "furnace"));
  document.querySelector("#objective-press").classList.toggle("done", state.buildings.some((b) => b.type === "press"));
  document.querySelectorAll("[data-build]").forEach((button) => {
    const type = button.dataset.build;
    button.classList.toggle("selected", type === state.selectedBuild);
    button.disabled = type !== "mine" && state.money < BUILDINGS[type].cost;
  });
  document.querySelector("#map-hint").textContent = state.selectedBuild ? `CONSTRUCTION : ${BUILDINGS[state.selectedBuild].name.toUpperCase()} · CLIQUE SUR UNE CASE LIBRE` : "CLIQUE SUR UNE MACHINE POUR L'INSPECTER";
  const selected = state.buildings.find((b) => b.id === state.selectedBuildingId);
  const info = document.querySelector("#selection-info");
  if (selected) {
    const def = BUILDINGS[selected.type];
    info.innerHTML = `<span class="eyebrow">MACHINE SÉLECTIONNÉE</span><strong>${def.name}</strong><small>Position ${selected.x + 1}, ${selected.y + 1} · ${def.recipe}</small>`;
  } else {
    info.innerHTML = '<span class="eyebrow">SÉLECTION</span><strong>Aucune machine sélectionnée</strong><small>Choisis une machine sur la carte pour voir ses détails.</small>';
  }
}

function draw() {
  renderFactory(canvas, state, hoverCell);
}

function setSpeed(speed) {
  state.speed = speed;
  document.querySelectorAll("[id^='speed-']").forEach((button) => button.classList.toggle("active", Number(button.id.split("-")[1]) === speed));
}

document.querySelectorAll("[data-build]").forEach((button) => {
  button.addEventListener("click", () => {
    state.selectedBuild = button.dataset.build === "mine" ? null : button.dataset.build;
    updateUI();
    notify(state.selectedBuild ? `Construction sélectionnée : ${BUILDINGS[state.selectedBuild].name}.` : "Mode inspection sélectionné.");
  });
});

canvas.addEventListener("pointermove", (event) => {
  const rect = canvas.getBoundingClientRect();
  const originX = rect.width / 2;
  const originY = Math.max(40, rect.height * .24);
  hoverCell = screenToGrid(event.clientX - rect.left, event.clientY - rect.top, originX, originY);
  if (hoverCell.x < 0 || hoverCell.y < 0 || hoverCell.x >= GRID_WIDTH || hoverCell.y >= GRID_HEIGHT) hoverCell = null;
  draw();
});
canvas.addEventListener("pointerleave", () => { hoverCell = null; draw(); });
canvas.addEventListener("click", (event) => {
  const rect = canvas.getBoundingClientRect();
  const cell = screenToGrid(event.clientX - rect.left, event.clientY - rect.top, rect.width / 2, Math.max(40, rect.height * .24));
  const existing = getBuildingAt(state, cell.x, cell.y);
  if (existing) {
    state.selectedBuildingId = existing.id;
    state.selectedBuild = null;
    updateUI(); draw();
    return;
  }
  if (!state.selectedBuild) { notify("Sélectionne une installation avant de construire."); return; }
  const result = buildAt(state, state.selectedBuild, cell.x, cell.y);
  if (!result.ok) { notify(result.reason); return; }
  notify(`${BUILDINGS[state.selectedBuild].name} construit avec succès.`);
  updateUI(); draw();
});

document.querySelector("#pause-btn").addEventListener("click", () => { state.paused = !state.paused; updateUI(); });
document.querySelector("#speed-1").addEventListener("click", () => setSpeed(1));
document.querySelector("#speed-2").addEventListener("click", () => setSpeed(2));
document.querySelector("#speed-3").addEventListener("click", () => setSpeed(3));
document.querySelector("#save-btn").addEventListener("click", async () => {
  try {
    const method = await saveGame(state);
    document.querySelector("#save-state").textContent = "Sauvegarde enregistrée";
    notify(`Partie sauvegardée (${method}).`);
  } catch (error) { notify(`Erreur de sauvegarde : ${error.message}`); }
});
document.querySelector("#load-btn").addEventListener("click", async () => {
  try {
    state = await loadGame();
    setSpeed(state.speed || 1);
    updateUI(); draw(); notify("Sauvegarde chargée.");
  } catch (error) { notify(error.message); }
});

function frame(now) {
  const delta = Math.min(250, now - lastFrame);
  lastFrame = now;
  accumulator += delta;
  while (accumulator >= STEP_MS) {
    stepSimulation(state, 1);
    accumulator -= STEP_MS;
    updateUI();
  }
  draw();
  requestAnimationFrame(frame);
}

window.addEventListener("resize", draw);
setSpeed(1);
updateUI();
draw();
requestAnimationFrame(frame);
