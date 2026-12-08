# Weather-Aware Truck Routing

A React + Django app that helps a truck driver choose the safest of three routes. It uses the forecast weather at each point at the time the truck is expected to reach it, together with the load weight and travel time.

- **Live app:** https://shazil-truck-routing.vercel.app
- **API:** https://truck-routing-api-l8xd.onrender.com/api/health/ (free tier: the first request after idle can take ~30 s)
- **Walkthrough:** _Loom link_

## What it does

1. The driver enters origin, destination, departure time and load weight, and picks a weather sampling interval of 10, 25 or 50 miles.
2. The backend gets **3 route options** and places a checkpoint every N miles along each one. Each checkpoint gets an **ETA** based on the truck's own pace along that route.
3. For every checkpoint it looks up the **hourly forecast for the hour the truck arrives there**, not the weather at departure. It then classifies the risk using the spec's wind, rain and snow thresholds plus the load rules.
4. The routes are ranked by: fewest Severe miles → fewest High miles → lowest average risk → shortest time. The app recommends the best one and explains in one sentence why it won.
5. The map shows:
   - all three routes;
   - checkpoints coloured by risk, with click-through details (ETA, wind/gust, rain, snow, the reason for the rating);
   - route summaries;
   - a **corridor weather heatmap with a 0–48 h slider**. A play button animates it, and a truck marker shows where the selected route has you at that hour.

## Architecture

```
frontend/  React 19 + Vite + MapLibre GL
  App.jsx               state: plan, selected route, forecast hour
  components/MapView    map, routes, checkpoints, heatmap, truck marker
  components/RouteCards ranked summaries with miles-by-risk bar
  components/CheckpointTable, ForecastSlider, TripForm
  lib.js                colours, map expressions, geometry helpers (unit-tested)

backend/   Django (JSON API, no database)
  trips/views.py        parse request → planner → JSON (+10 min response cache)
  trips/core/           pure Python, no Django imports, fully unit-tested
    risk.py             thresholds, load rules, continuous index for the heatmap
    checkpoints.py      sampling every N miles, truck ETAs
    recommend.py        per-route summary, ranking, explanation
    heatmap.py          corridor grid + 49 hourly frames
    planner.py          orchestration
    providers/          routing (Mapbox or OSRM), geocoding, Open-Meteo weather
```

The core logic is kept separate from Django so that every rule can be tested without HTTP or a framework. The providers are injected, and the planner tests run against fake routers and fake weather.

### APIs

| Need | Provider | Notes |
|---|---|---|
| Routing | Mapbox Directions if `MAPBOX_TOKEN` is set, otherwise the public OSRM server | Same response format, so one parser handles both |
| Geocoding | Mapbox if a token is set, otherwise OpenStreetMap Nominatim | `lat, lon` input is also accepted |
| Weather | Open-Meteo hourly forecast | Free, no key. Fields: wind, gusts, rain, snowfall |

## Decisions and assumptions

The spec leaves some points open. These are the choices I made:

- **Boundary values go to the higher band.** Rain at exactly 0.25 in/hr appears in both Moderate and High, and is classified High. When the table is ambiguous, the safer call wins. Wind at 34.9 mph is Moderate and 35 mph is High.
- **"No Travel" ranks below everything.** The ranking rules don't mention it. Any route with a No Travel checkpoint sorts after every route that has none, even one with many Severe miles. If every route is blocked, the app recommends the one with the fewest No Travel miles and suggests delaying departure.
- **The wind rule uses gusts by default.** Gusts are what tip high-sided trailers. A toggle switches to sustained wind; both values are shown at every checkpoint.
- **Average risk has a tolerance.** Average risks within 0.25 of each other count as equal, so travel time decides. Without this, a route 4 hours slower would win over a 0.00 vs 0.05 difference, which is one brief Moderate checkpoint.
- **Load rules apply to wind only**, as written in the spec, and can only raise a level. Exactly 30,000 lb is not "> 30,000 lb".
- **Checkpoint miles.** Each checkpoint represents half the distance to each of its neighbours, so a route's Severe and High miles add up to its real length. Average risk is weighted by mileage on a 0 (Low) to 4 (No Travel) scale.
- **Truck pace.** Routers return car speeds, so every segment is capped at **65 mph**. Slower times from traffic or city streets are kept. All ETAs and the "shortest time" tie-break use this truck time.
- **Fewer than 3 alternatives.** Routers often return only 1–2. In that case the backend requests extra routes through a waypoint offset to either side of the straight line. Any candidate that is more than 1.6× the fastest route, or overlaps an existing route by more than 80%, is discarded. Candidates that double back are also discarded, because a waypoint that lands on a side road makes the route drive in and out. These routes are labelled "via waypoint" in the UI.
- **The heatmap slider runs from departure**, rounded down to the hour, to +48 h. The forecast is shown for the whole corridor, and the truck marker shows where you'd be at each hour.
- **Forecast horizon.** Departure must be within 13 days. Checkpoints beyond the forecast horizon are shown as "No data", left out of the score, and flagged in a warning.

## Performance

- **The slider never touches the network.** All 49 hourly heatmap frames are computed in one pass and sent with the plan. Moving the slider changes one MapLibre paint expression (`['get', 'h12']`), so the GPU repaints without re-uploading any data.
- **One weather fetch per plan.** Checkpoints for all 3 routes and the heatmap grid share a single batched Open-Meteo call:
  - points are snapped to a 0.1° grid, which matches the forecast model's resolution, so nearby points share one lookup;
  - up to 100 locations go in each request, with chunks fetched in parallel;
  - results are cached for 30 minutes.
- **Bounded heatmap size.** The heatmap grid is capped at 300 cells; it gets coarser for very long trips. A coast-to-coast plan computes in about 0.3 s, excluding network time.
- **Routes and the map.** Route geometry is downsampled to at most 2,500 vertices. Selecting a route only changes styles; no data is re-uploaded to the map.
- **Repeat requests.** Identical requests within 10 minutes are served from Django's cache.
- **Weather fallback.** Free hosts share outbound IPs, so Open-Meteo's per-IP free quota can be used up by other tenants of the same host. When that happens, the API returns `weather_needed`, which lists the exact points and date window. The browser then runs the same Open-Meteo query from its own IP and posts the results back. Parsing, units and all risk logic still run in Django. A circuit breaker skips the server-side attempt for 10 minutes after a daily-limit error.

## Run locally

```bash
# backend
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest                                                  # 73 tests
python manage.py runserver                              # http://localhost:8000

# frontend (new terminal)
cd frontend
npm install
cp .env.example .env                                    # VITE_API_URL=http://localhost:8000
npm run dev                                             # http://localhost:5173
npm test
```

## Deploy

**Backend → Render.** Create a new Blueprint from this repo; it picks up `render.yaml`. Set:
- `CORS_ALLOWED_ORIGINS` to your Vercel URL;
- `MAPBOX_TOKEN`, optional but recommended because the public OSRM and Nominatim servers are rate-limited.

**Frontend → Vercel.** Import the repo, set the root directory to `frontend`, and set the env var `VITE_API_URL=https://<your-render-app>.onrender.com`.

Render's free tier sleeps when idle, so the first request after a pause can take about 30 seconds.

## API

`POST /api/plan/`
```json
{"origin": "Dallas, TX", "destination": "Denver, CO", "departure": "2026-12-09T14:00:00Z",
 "load_lb": 38000, "interval_mi": 25, "wind_basis": "gust"}
```
The response contains:
- `routes[]`: geometry, summary, rank, and checkpoints with ETA, weather and risk;
- `recommendation`: `route_id` and `explanation`;
- `heatmap`: `start`, `points`, and 49 `frames`;
- `warnings`.

## Limitations

- Routing uses a car profile with a truck speed cap. It does not avoid low bridges, weight-restricted roads or hazmat routes; a truck-routing API (HERE, PC*Miler) would be the next step.
- Weather is a model forecast at roughly 10 km resolution. Very local effects, such as mountain-pass gusts, can be worse than forecast.
