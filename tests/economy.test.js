import { describe, expect, it } from "vitest";
import { buildAt, canBuild, sellComponents } from "../src/game/economy.js";
import { createInitialState } from "../src/game/state.js";

describe("factory economy", () => {
  it("charges the correct price when placing a furnace", () => {
    const state = createInitialState();
    expect(canBuild(state, "furnace", 4, 4)).toBe(true);
    const result = buildAt(state, "furnace", 4, 4);
    expect(result.ok).toBe(true);
    expect(state.money).toBe(115_000);
  });

  it("does not allow overlapping buildings", () => {
    const state = createInitialState();
    expect(buildAt(state, "furnace", 2, 3).ok).toBe(false);
  });

  it("sells all finished components and credits the account", () => {
    const state = createInitialState();
    state.inventory.parts = 4;
    const revenue = sellComponents(state);
    expect(revenue).toBe(5_000);
    expect(state.money).toBe(155_000);
    expect(state.inventory.parts).toBe(0);
  });
});
