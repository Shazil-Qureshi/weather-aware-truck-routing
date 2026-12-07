import { useState } from 'react';
import { defaultDeparture } from '../lib';

const INTERVALS = [10, 25, 50];

export default function TripForm({ onSubmit, loading }) {
  const [form, setForm] = useState({
    origin: 'Dallas, TX',
    destination: 'Denver, CO',
    departure: defaultDeparture(),
    load_lb: 38000,
    interval_mi: 25,
    wind_basis: 'gust',
  });
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  const submit = (e) => {
    e.preventDefault();
    onSubmit({
      ...form,
      // datetime-local is the driver's local time; send an absolute UTC instant
      departure: new Date(form.departure).toISOString(),
      load_lb: Number(form.load_lb),
      interval_mi: Number(form.interval_mi),
    });
  };

  return (
    <form className="trip-form" onSubmit={submit}>
      <label>
        Origin
        <input value={form.origin} onChange={set('origin')} placeholder="City, address or lat, lon" required />
      </label>
      <label>
        Destination
        <input value={form.destination} onChange={set('destination')} placeholder="City, address or lat, lon" required />
      </label>
      <div className="row">
        <label>
          Departure
          <input type="datetime-local" value={form.departure} onChange={set('departure')} required />
        </label>
        <label>
          Load (lb)
          <input type="number" min="0" max="100000" step="500" value={form.load_lb} onChange={set('load_lb')} required />
        </label>
      </div>
      <div className="row">
        <label>
          Weather every
          <div className="segmented" role="radiogroup">
            {INTERVALS.map((mi) => (
              <button
                key={mi}
                type="button"
                role="radio"
                aria-checked={Number(form.interval_mi) === mi}
                className={Number(form.interval_mi) === mi ? 'on' : ''}
                onClick={() => setForm((f) => ({ ...f, interval_mi: mi }))}
              >
                {mi} mi
              </button>
            ))}
          </div>
        </label>
        <label>
          Wind rule uses
          <select value={form.wind_basis} onChange={set('wind_basis')}>
            <option value="gust">Gusts (safer)</option>
            <option value="sustained">Sustained wind</option>
          </select>
        </label>
      </div>
      <button className="primary" type="submit" disabled={loading}>
        {loading ? 'Checking routes and forecasts…' : 'Find safest route'}
      </button>
    </form>
  );
}
