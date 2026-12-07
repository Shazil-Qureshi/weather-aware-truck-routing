// Shared constants and pure helpers (no React, no map) - unit tested in lib.test.js.

export const LEVELS = ['Low', 'Moderate', 'High', 'Severe', 'No Travel'];
export const LEVEL_COLORS = ['#2f9e44', '#f2c200', '#f08c00', '#e03131', '#7a0c2e'];
export const UNKNOWN_COLOR = '#adb5bd';
export const ROUTE_COLORS = ['#1c7ed6', '#7048e8', '#0c8599'];

export function levelColor(level) {
  return level == null ? UNKNOWN_COLOR : LEVEL_COLORS[level];
}

// MapLibre expression: continuous risk index (0..4) -> colour. -1 = no data.
export function heatColorExpr(prop) {
  return [
    'interpolate', ['linear'], ['coalesce', ['get', prop], -1],
    -1, UNKNOWN_COLOR,
    0, LEVEL_COLORS[0],
    1, LEVEL_COLORS[1],
    2, LEVEL_COLORS[2],
    3, LEVEL_COLORS[3],
    4, LEVEL_COLORS[4],
  ];
}

// Low risk stays faint so the danger zones stand out.
export function heatOpacityExpr(prop) {
  return [
    'interpolate', ['linear'], ['coalesce', ['get', prop], -1],
    -1, 0,
    0, 0.06,
    1, 0.32,
    2, 0.45,
    4, 0.6,
  ];
}

const R_MI = 3958.7613;
const rad = (d) => (d * Math.PI) / 180;

export function haversineMi([lon1, lat1], [lon2, lat2]) {
  const dLat = rad(lat2 - lat1);
  const dLon = rad(lon2 - lon1);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 2 * R_MI * Math.asin(Math.min(1, Math.sqrt(h)));
}

export function cumulativeMiles(coords) {
  const out = [0];
  for (let i = 1; i < coords.length; i++) out.push(out[i - 1] + haversineMi(coords[i - 1], coords[i]));
  return out;
}

// Linear interpolation of ys at x (xs ascending); clamps at the ends.
export function interp(xs, ys, x) {
  if (x <= xs[0]) return ys[0];
  if (x >= xs[xs.length - 1]) return ys[ys.length - 1];
  let lo = 0;
  let hi = xs.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (xs[mid] <= x) lo = mid;
    else hi = mid;
  }
  const t = xs[hi] === xs[lo] ? 0 : (x - xs[lo]) / (xs[hi] - xs[lo]);
  return ys[lo] + t * (ys[hi] - ys[lo]);
}

export function pointAtMile(coords, cum, mile) {
  return [interp(cum, coords.map((c) => c[0]), mile), interp(cum, coords.map((c) => c[1]), mile)];
}

/**
 * Where the truck is `hoursAfterDeparture` into the trip, following the road
 * geometry. Returns { position, status } where status is
 * 'waiting' | 'driving' | 'arrived'.
 */
export function truckPositionAt(route, cum, hoursAfterDeparture) {
  const cps = route.checkpoints;
  const coords = route.geometry;
  const last = cps[cps.length - 1];
  if (hoursAfterDeparture <= 0) return { position: coords[0], status: 'waiting', mile: 0 };
  if (hoursAfterDeparture >= last.hours_from_departure) {
    return { position: coords[coords.length - 1], status: 'arrived', mile: last.mile };
  }
  const mile = interp(cps.map((c) => c.hours_from_departure), cps.map((c) => c.mile), hoursAfterDeparture);
  // geometry miles vs checkpoint miles differ slightly (downsampling); scale to fit
  const scaled = (mile / last.mile) * cum[cum.length - 1];
  return { position: pointAtMile(coords, cum, scaled), status: 'driving', mile };
}

export function formatDuration(seconds) {
  const mins = Math.round(seconds / 60);
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return `${h}h ${String(m).padStart(2, '0')}m`;
}

const timeFmt = new Intl.DateTimeFormat(undefined, {
  weekday: 'short', hour: '2-digit', minute: '2-digit',
});
export function formatTime(iso) {
  return timeFmt.format(new Date(iso));
}

export function addHours(iso, h) {
  return new Date(new Date(iso).getTime() + h * 3600_000).toISOString();
}

// Value for <input type="datetime-local"> one hour from now, on the hour.
export function defaultDeparture(now = new Date()) {
  const d = new Date(now.getTime() + 3600_000);
  d.setMinutes(0, 0, 0);
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:00`;
}
