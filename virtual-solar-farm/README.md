# Virtual Solar Farm

## frontend-3d — 3D solar farm demo + two showcase scenes

```
cd frontend-3d
npm install
node build.mjs                    # -> out/index.html (solar farm demo)
node build-sc.mjs src/dc.js dc "KL-7 Data Centre" "Data centre showcase" "Server floor"
node build-sc.mjs src/factory.js factory "PN-3 Electronics Plant" "Factory showcase" "Work floor"
```

Each output is one self-contained HTML file: three.js, Xbot.glb and the grass texture are bundled in.

- `src/main.js` — solar farm scene, agents and the demo story
- `src/core.js` — shared renderer, lighting, PV arrays, people
- `src/showcase.js` — two-layer showcase engine (roof / work floor, personas)
- `src/dc.js`, `src/factory.js` — the two showcase scenes

## mock-northbound — FusionSolar-style northbound mock + simulator

```
cd mock-northbound
pip install -r requirements.txt
python generate.py --scenario demo --out out          # static dataset (about 10 s)
python examples/monitor_rule.py out/history           # the wake-up rule over that history
VSF_SPEED=60 uvicorn server:app --port 8000           # live mock API, 1 real second = 1 sim minute
```

Details in `mock-northbound/README.md`. Never expose `out/truth` or `/sim/truth` to the agents or the platform.

## pitch-deck

Open either HTML file in a browser. Arrow keys, the on-screen buttons or a swipe change slides.
`pitch-deck-zh.html` still has the older business model; `pitch-deck-en.html` is current.
