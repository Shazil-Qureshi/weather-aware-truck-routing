import { LEVELS, LEVEL_COLORS, ROUTE_COLORS, addHours, formatDuration, formatTime } from '../lib';

function RiskBar({ milesByLevel, total }) {
  return (
    <div className="risk-bar" aria-label="Miles by risk level">
      {LEVELS.map((name, i) => {
        const mi = milesByLevel[name] || 0;
        if (!mi) return null;
        return (
          <span
            key={name}
            style={{ width: `${(mi / total) * 100}%`, background: LEVEL_COLORS[i] }}
            title={`${name}: ${mi} mi`}
          />
        );
      })}
    </div>
  );
}

export default function RouteCards({ data, selectedId, onSelect }) {
  const routes = [...data.routes].sort((a, b) => a.rank - b.rank);
  return (
    <div className="route-cards">
      {routes.map((r) => {
        const s = r.summary;
        const arrival = addHours(data.request.departure, s.duration_s / 3600);
        return (
          <button
            key={r.id}
            type="button"
            className={`route-card ${r.id === selectedId ? 'selected' : ''} ${s.blocked ? 'blocked' : ''}`}
            onClick={() => onSelect(r.id)}
          >
            <div className="route-head">
              <span className="route-dot" style={{ background: ROUTE_COLORS[r.id] }} />
              <strong>{r.name}</strong>
              {r.recommended && <span className="badge good">Recommended</span>}
              {s.blocked && <span className="badge bad">No Travel</span>}
              <span className="rank">#{r.rank}</span>
            </div>
            <div className="route-stats">
              <span>{s.distance_mi.toFixed(0)} mi</span>
              <span>{formatDuration(s.duration_s)}</span>
              <span>Arrive {formatTime(arrival)}</span>
            </div>
            <RiskBar milesByLevel={s.miles_by_level} total={s.distance_mi || 1} />
            <div className="route-risk">
              <span>Severe <b>{s.severe_mi.toFixed(0)} mi</b></span>
              <span>High <b>{s.high_mi.toFixed(0)} mi</b></span>
              <span>Avg risk <b>{s.avg_risk.toFixed(2)}</b></span>
              {s.no_travel_mi > 0 && <span>No Travel <b>{s.no_travel_mi.toFixed(0)} mi</b></span>}
            </div>
            {r.source === 'via-point' && <div className="note">Alternative generated via a waypoint</div>}
          </button>
        );
      })}
    </div>
  );
}
