import { useEffect, useState } from 'react';
import { addHours, formatTime } from '../lib';

const PLAY_STEP_MS = 400;

export default function ForecastSlider({ start, hours, value, onChange, arrivalHour }) {
  const [playing, setPlaying] = useState(false);
  const max = hours - 1;

  useEffect(() => {
    if (!playing) return undefined;
    const id = setInterval(() => {
      onChange((h) => (h >= max ? 0 : h + 1));
    }, PLAY_STEP_MS);
    return () => clearInterval(id);
  }, [playing, max, onChange]);

  const arrivalPct = arrivalHour != null && arrivalHour <= max ? (arrivalHour / max) * 100 : null;

  return (
    <div className="slider-panel">
      <button
        type="button"
        className="play"
        onClick={() => setPlaying((p) => !p)}
        aria-label={playing ? 'Pause' : 'Play'}
      >
        {playing ? '❚❚' : '▶'}
      </button>
      <div className="slider-body">
        <div className="slider-label">
          <strong>+{value} h</strong> · {formatTime(addHours(start, value))}
          <span className="muted"> — weather heatmap forecast hour</span>
        </div>
        <div className="slider-track">
          <input
            type="range"
            min="0"
            max={max}
            step="1"
            value={value}
            onChange={(e) => onChange(Number(e.target.value))}
            aria-label="Forecast hour"
          />
          {arrivalPct != null && (
            <span className="arrival-tick" style={{ left: `${arrivalPct}%` }} title="Arrival on selected route" />
          )}
        </div>
        <div className="slider-scale"><span>0 h</span><span>24 h</span><span>48 h</span></div>
      </div>
    </div>
  );
}
