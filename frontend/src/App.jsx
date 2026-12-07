import { useCallback, useRef, useState } from 'react';
import { planTrip } from './api';
import CheckpointTable from './components/CheckpointTable';
import ForecastSlider from './components/ForecastSlider';
import MapView from './components/MapView';
import RouteCards from './components/RouteCards';
import TripForm from './components/TripForm';

export default function App() {
  const [plan, setPlan] = useState(null);         // { data, selectedId } kept together
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState(null);
  const [hour, setHour] = useState(0);
  const [focus, setFocus] = useState(null);
  const abortRef = useRef(null);

  const data = plan?.data ?? null;
  const selectedId = plan?.selectedId ?? 0;

  const submit = useCallback(async (body) => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setLoading(true);
    setError(null);
    try {
      const result = await planTrip(body, ctrl.signal, setStatus);
      setPlan({ data: result, selectedId: result.recommendation.route_id });
      setHour(0);
      setFocus(null);
    } catch (err) {
      if (err.name !== 'AbortError') setError(err.message);
    } finally {
      if (abortRef.current === ctrl) setLoading(false);
    }
  }, []);

  const selectRoute = useCallback((id) => setPlan((p) => (p ? { ...p, selectedId: id } : p)), []);
  const pickCheckpoint = useCallback((routeId, index) => {
    selectRoute(routeId);
    setFocus({ routeId, index, at: Date.now() });
  }, [selectRoute]);

  const selected = data?.routes[selectedId];
  const arrivalHour = selected
    ? (new Date(data.request.departure) - new Date(data.heatmap.start)) / 3600_000
      + selected.summary.duration_s / 3600
    : null;

  return (
    <div className="app">
      <aside className="sidebar">
        <header>
          <h1>Weather-Aware Truck Routing</h1>
          <p className="muted">Pick the safest of three routes using forecast weather at the time the truck actually gets there.</p>
        </header>

        <TripForm onSubmit={submit} loading={loading} />
        {error && <div className="error">{error}</div>}

        {data && (
          <>
            <section className={`recommendation ${data.routes[data.recommendation.route_id].summary.blocked ? 'warn' : ''}`}>
              <div className="rec-label">Recommendation</div>
              <p>{data.recommendation.explanation}</p>
            </section>
            {data.warnings.map((w) => <div key={w} className="warning">{w}</div>)}

            <RouteCards data={data} selectedId={selectedId} onSelect={selectRoute} />

            <section>
              <h2>{selected.name} checkpoints <span className="muted">every {data.request.interval_mi} mi</span></h2>
              <CheckpointTable route={selected} onPick={pickCheckpoint} />
            </section>
            <footer className="muted small">
              Routing: {data.providers.routing} · Weather: Open-Meteo ·
              {' '}Wind rule uses {data.request.wind_basis === 'gust' ? 'gusts' : 'sustained wind'}
            </footer>
          </>
        )}
      </aside>

      <main className="main">
        <MapView data={data} selectedId={selectedId} onSelectRoute={selectRoute} hour={hour} focus={focus} />
        {data && (
          <ForecastSlider
            start={data.heatmap.start}
            hours={data.heatmap.hours}
            value={hour}
            onChange={setHour}
            arrivalHour={arrivalHour}
          />
        )}
        {loading && <div className="loading-overlay"><div className="spinner" />{status || 'Working…'}</div>}
      </main>
    </div>
  );
}
