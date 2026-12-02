# FANIX INDUSTRY EMPIRE

A PC-first HTML5 industrial management simulation. Build a factory from a small mining workshop into a multi-sector industrial empire.

## Current development status

**Prototype foundation (first playable slice in progress):**
- Isometric 2D factory plot rendered with Canvas.
- Placeable production buildings.
- Ore → metal → components production chain.
- CNY economy, inventory, automatic component sales.
- Pause, simulation speed, local save/load.
- Responsive desktop-first management interface.

This is an evolving game project, not a finished commercial game.

## Run locally

Requirements: Node.js 20 or newer.

```bash
npm install
npm run dev
```

Open the local URL printed by Vite.

## Build and test

```bash
npm test
npm run build
npm run preview
```

## Controls
- Select a building in the construction panel.
- Click an empty tile on the factory map to place it.
- Click an existing building to inspect it.
- Use pause and speed controls to manage the simulation.
- Save locally from the top bar.

## Project structure

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/ROADMAP.md](docs/ROADMAP.md).
