import { describe, expect, it } from "vitest";
import { createInitialState } from "../src/game/state.js";
import { stepSimulation } from "../src/game/simulation.js";

describe("production simulation", () => {
  it("extracts two ore every four seconds", () => {
    const state = createInitialState();
    stepSimulation(state, 4);
    expect(state.inventory.ore).toBe(12);
  });

  it("converts ore into metal when a furnace is installed", () => {
    const state = createInitialState();
    state.buildings.push({ id: "building-2", type: "furnace", x: 4, y: 3, progress: 0, active: true });
    stepSimulation(state, 6);
    expect(state.inventory.ore).toBe(9);
    expect(state.inventory.metal).toBe(2);
  });

  it("does not advance while paused", () => {
    const state = createInitialState();
    state.paused = true;
    stepSimulation(state, 10);
    expect(state.elapsedSeconds).toBe(0);
    expect(state.inventory.ore).toBe(10);
  });
});
