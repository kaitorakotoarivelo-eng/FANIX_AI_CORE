# FANIX INDUSTRY EMPIRE — Technical Architecture

## Product direction
PC-first HTML5 industrial management simulation, playable in Edge and Chrome. The first release prioritizes a readable 2D isometric factory, tangible production chains, economic decisions and persistent local saves.

## Technology
- Vite: local development server and production bundling.
- Vanilla JavaScript ES modules: small dependency footprint and clear ownership.
- HTML/CSS: management UI.
- Canvas 2D: isometric world rendering.
- IndexedDB: versioned local save storage (with graceful localStorage fallback).
- Vitest: deterministic unit tests.

## Runtime layers
1. **Presentation** — DOM panels, HUD, notifications and Canvas renderer.
2. **Application** — user commands, construction selection, placement and save/load orchestration.
3. **Simulation domain** — game state, production recipes, inventory, economy, contracts and time.
4. **Persistence** — versioned save schema and migration boundary.

## Domain boundaries
- `state.js`: initial state, validation and immutable-ish state helpers.
- `economy.js`: costs, selling prices and balance changes.
- `simulation.js`: fixed-step production and sales.
- `render.js`: pure-ish drawing from state; no economic side effects.
- `main.js`: DOM events, game loop and module orchestration.
- `storage.js`: save schema and browser persistence.

## First playable slice
- 12 × 10 build grid.
- Starter mine.
- Mine produces ore.
- Furnace converts ore to metal.
- Press converts metal to components.
- Components are sold automatically in batches.
- CNY balance, inventory, machine costs and basic objectives.
- Pause, 1× / 2× / 3× simulation speed and save/load.

## Quality rules
- Simulation uses fixed one-second steps; rendering uses requestAnimationFrame.
- Rendering never changes the game state.
- All money values are integer CNY.
- Save data is versioned and validated before loading.
- Core economy and production logic have unit tests.
- Avoid large frameworks and heavyweight assets in the early builds.

## Planned expansion
1. Workers, wages, electricity, maintenance and logistics.
2. Research tree, machine upgrades and production efficiency.
3. Additional raw materials, recipes and product families.
4. Contracts, market demand, dynamic prices and competitors.
5. Larger plots, warehouses, roads, trucks and rail.
6. Electronics, robotics, energy and vehicle manufacturing.
7. Scenarios, milestones, achievements and mod-friendly data definitions.
