const API_URL = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/$/, '');
const OPEN_METEO = 'https://api.open-meteo.com/v1/forecast';
const CHUNK = 100;

async function postPlan(body, signal) {
  let resp;
  try {
    resp = await fetch(`${API_URL}/api/plan/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    });
  } catch (err) {
    if (err.name === 'AbortError') throw err;
    throw new Error('Could not reach the server. It may be waking up - try again in 30 seconds.');
  }
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.error || `Request failed (${resp.status})`);
  return data;
}

/**
 * Same Open-Meteo query the server would run, made from the browser.
 * Free hosting shares outbound IPs, so the server's free weather quota can be
 * exhausted by other tenants; each browser has its own. Risk logic stays on
 * the server - this only moves the HTTP call.
 */
async function fetchForecasts(need, signal) {
  const chunks = [];
  for (let i = 0; i < need.points.length; i += CHUNK) chunks.push(need.points.slice(i, i + CHUNK));

  const results = await Promise.all(chunks.map(async (pts) => {
    const params = new URLSearchParams({
      latitude: pts.map((p) => p[1].toFixed(4)).join(','),
      longitude: pts.map((p) => p[0].toFixed(4)).join(','),
      hourly: need.hourly,
      wind_speed_unit: 'mph',
      timeformat: 'unixtime',
      timezone: 'GMT',
      start_date: need.start_date,
      end_date: need.end_date,
    });
    const resp = await fetch(`${OPEN_METEO}?${params}`, { signal });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(`Weather service: ${data.reason || resp.status}`);
    const items = Array.isArray(data) ? data : [data];
    return items.map((it) => ({ hourly: it.hourly }));
  }));

  return { points: need.points, items: results.flat() };
}

export async function planTrip(body, signal, onStatus = () => {}) {
  onStatus('Finding routes and forecasts…');
  const first = await postPlan(body, signal);
  if (!first.weather_needed) return first;

  onStatus('Fetching 49 hours of forecasts…');
  const forecasts = await fetchForecasts(first.weather_needed, signal);
  onStatus('Scoring routes…');
  return postPlan({ ...body, forecasts }, signal);
}
