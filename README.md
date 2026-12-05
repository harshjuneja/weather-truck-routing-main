# Weather-Aware Truck Routing

React + Django app that compares 3 driving routes for a truck and recommends the
safest one based on **weather risk, load weight and travel time**.

**Live demo:** _add your Vercel URL here_  
**API:** _add your Render URL here_  
**Walkthrough video:** _add your Loom link here_

## Features
- Origin, destination, departure time and load weight input
- Up to 3 route options (OSRM) shown on a Leaflet map
- Weather sampled along each route at checkpoints, using the truck's **ETA at each checkpoint**
- Per-checkpoint risk (Low / Moderate / High / Severe / No Travel) using the provided thresholds and load rules
- Recommendation: fewest No Travel miles, then fewest Severe miles, then fewest High miles, then lowest average risk, then shortest time
- Route cards, checkpoint table and map popups (ETA, wind, rain, snow, risk)
- Weather-risk **heatmap** along the corridor with a **0-48 hour slider** (hours after departure)

## How it works
1. `POST /api/routes` geocodes both places (Nominatim), requests routes (OSRM) and places checkpoints with their ETAs (ETA = departure + route duration x checkpoint mile / route miles).
2. **The browser downloads the forecast** for all checkpoints from Open-Meteo in one batched request (`frontend/src/weather.js`). Doing this client-side means every visitor uses their own free weather quota; a shared server IP (e.g. Render free tier) quickly exhausts it.
3. `POST /api/assess` sends the forecast back; `api/risk.py` takes the forecast hour nearest each ETA, classifies the checkpoint (worst of wind / rain / snow, then load rules) and summarises miles per risk level.
4. Routes are ranked lexicographically and the response includes a plain-English reason for the pick.
5. The heatmap works the same way: the browser downloads 0-48 h of forecast for ~70 corridor points, `POST /api/heatmap-assess` returns the risk for every hour in one payload, so moving the slider just swaps data on the client (no requests, smooth).

All risk rules and the recommendation logic stay in the Django backend. `POST /api/plan` and `POST /api/heatmap` also exist as server-side-weather equivalents (optionally with an `OPEN_METEO_API_KEY` env var).

## Assumptions (please read)
- **Checkpoint spacing:** 10 miles for trips up to 150 mi, 25 miles up to 500 mi, 50 miles beyond.
- **Threshold edges:** lower bound inclusive (e.g. rain 0.25 in/hr = High). "No Travel" is `>= 55` mph for wind and strictly `>` 1.00 / 3.0 for rain / snow, as in the table.
- **Load rules only escalate** risk, never lower it.
- **No Travel miles rank first** in the recommendation, because a route that cannot be driven should never beat one that can.
- **Miles per risk level:** each checkpoint owns the road halfway to its neighbours, so totals equal the route length.
- **Travel time:** OSRM car time x 1.10 to approximate a truck.
- **Wind** uses sustained 10 m wind speed (not gusts). Forecast covers 16 days.
- **Heatmap hours** count from the departure time (or now, if departure is in the past).

## Run locally
Requirements: Python 3.10+, Node.js 18+.

```bash
# terminal 1 - backend
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py runserver         # http://127.0.0.1:8000

# terminal 2 - frontend
cd frontend
npm install
npm run dev                        # http://localhost:5173
```

Tests (risk rules, recommendation, geometry): `cd backend && python -m unittest api.tests -v`

## API
`POST /api/routes` - `{ "origin", "destination", "departure" }` -> routes + checkpoints  
`POST /api/assess` - `{ routes, series, base, load_lb }` -> risk, summaries, recommendation  
`POST /api/heatmap-assess` - `{ points, series, base, start, load_lb }` -> risk per hour  
`POST /api/plan` (all-in-one, server downloads weather)
```json
{ "origin": "Chicago, IL", "destination": "Denver, CO",
  "departure": "2026-12-05T14:00:00Z", "load_lb": 42000 }
```
`POST /api/heatmap` - `{ "points": [[lat, lon], ...], "departure": "...", "load_lb": 42000 }`  
`GET /api/health`

## Deployment
- Backend: Render web service, root `backend`, build `pip install -r requirements.txt`, start `gunicorn config.wsgi`.
  Env: `DEBUG=0`, `DJANGO_SECRET_KEY=<random>`.
- Frontend: Vercel, root `frontend`, env `VITE_API_URL=<backend url>`.

## Known limitations
- Uses the free public OSRM demo server and Nominatim (fair-use limits; swap in Mapbox / GraphHopper for production).
- OSRM sometimes returns fewer than 3 alternatives; extra routes are forced via a sideways via-point and the UI warns if fewer than 3 are found.
- ETA is proportional to distance rather than per-segment speed.
