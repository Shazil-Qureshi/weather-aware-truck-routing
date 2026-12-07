import { LEVEL_COLORS, UNKNOWN_COLOR, formatTime } from '../lib';

export default function CheckpointTable({ route, onPick }) {
  return (
    <div className="cp-table-wrap">
      <table className="cp-table">
        <thead>
          <tr>
            <th>Mile</th>
            <th>ETA</th>
            <th>Wind / gust</th>
            <th>Rain</th>
            <th>Snow</th>
            <th>Risk</th>
          </tr>
        </thead>
        <tbody>
          {route.checkpoints.map((cp) => {
            const w = cp.weather;
            const r = cp.risk;
            return (
              <tr key={cp.index} onClick={() => onPick(route.id, cp.index)} title={r?.reasons.join('; ') || ''}>
                <td>{cp.mile.toFixed(0)}</td>
                <td>{formatTime(cp.eta)}</td>
                <td>{w ? `${w.wind_mph.toFixed(0)} / ${w.gust_mph == null ? '–' : w.gust_mph.toFixed(0)}` : '–'}</td>
                <td>{w ? w.rain_in_hr.toFixed(2) : '–'}</td>
                <td>{w ? w.snow_in_hr.toFixed(2) : '–'}</td>
                <td>
                  <span className="chip" style={{ background: r ? LEVEL_COLORS[r.level] : UNKNOWN_COLOR }}>
                    {r ? r.label : 'No data'}
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
