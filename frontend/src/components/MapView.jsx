import { useEffect, useMemo, useRef, useState } from 'react';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import {
  LEVELS, LEVEL_COLORS, ROUTE_COLORS, UNKNOWN_COLOR, cumulativeMiles, formatTime,
  heatColorExpr, heatOpacityExpr, truckPositionAt,
} from '../lib';

const BASE_STYLE = {
  version: 8,
  sources: {
    carto: {
      type: 'raster',
      tiles: ['a', 'b', 'c'].map((s) => `https://${s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}@2x.png`),
      tileSize: 256,
      attribution: '© OpenStreetMap contributors © CARTO',
    },
  },
  layers: [{ id: 'basemap', type: 'raster', source: 'carto' }],
};

const EMPTY = { type: 'FeatureCollection', features: [] };

// Grid cells are ~0.2° apart; radius ≈ one cell at every zoom so blobs blend into a field.
const CELL_RADIUS = ['interpolate', ['exponential', 2], ['zoom'], 0, 0.3, 12, 1230];

function addLayers(map) {
  map.addSource('heat', { type: 'geojson', data: EMPTY });
  map.addSource('routes', { type: 'geojson', data: EMPTY });
  map.addSource('checkpoints', { type: 'geojson', data: EMPTY });

  map.addLayer({
    id: 'heat',
    type: 'circle',
    source: 'heat',
    paint: {
      'circle-radius': CELL_RADIUS,
      'circle-blur': 0.9,
      'circle-color': heatColorExpr('h0'),
      'circle-opacity': heatOpacityExpr('h0'),
    },
  });
  map.addLayer({
    id: 'routes-casing',
    type: 'line',
    source: 'routes',
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': '#ffffff', 'line-width': 7, 'line-opacity': 0.9 },
  });
  map.addLayer({
    id: 'routes-line',
    type: 'line',
    source: 'routes',
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: {
      'line-color': ['match', ['get', 'id'], 0, ROUTE_COLORS[0], 1, ROUTE_COLORS[1], ROUTE_COLORS[2]],
      'line-width': 4,
    },
  });
  map.addLayer({
    id: 'checkpoints',
    type: 'circle',
    source: 'checkpoints',
    paint: {
      'circle-color': [
        'match', ['get', 'level'],
        0, LEVEL_COLORS[0], 1, LEVEL_COLORS[1], 2, LEVEL_COLORS[2], 3, LEVEL_COLORS[3], 4, LEVEL_COLORS[4],
        UNKNOWN_COLOR,
      ],
      'circle-stroke-color': '#ffffff',
      'circle-stroke-width': 1.5,
      'circle-radius': 5,
    },
  });
}

function popupHtml(route, cp) {
  const w = cp.weather;
  const r = cp.risk;
  const rows = w
    ? `<tr><td>Wind</td><td>${w.wind_mph} mph${w.gust_mph != null ? ` (gusts ${w.gust_mph})` : ''}</td></tr>
       <tr><td>Rain</td><td>${w.rain_in_hr.toFixed(2)} in/hr</td></tr>
       <tr><td>Snow</td><td>${w.snow_in_hr.toFixed(2)} in/hr</td></tr>`
    : '<tr><td colspan="2">No forecast for this time</td></tr>';
  const reasons = r && r.reasons.length ? `<div class="pop-reasons">${r.reasons.join('<br/>')}</div>` : '';
  const color = r ? LEVEL_COLORS[r.level] : UNKNOWN_COLOR;
  return `<div class="pop">
    <div class="pop-title">${route.name} · mile ${cp.mile}</div>
    <div class="pop-level" style="background:${color}">${r ? r.label : 'Unknown'}</div>
    <div class="pop-eta">ETA ${formatTime(cp.eta)} (+${cp.hours_from_departure.toFixed(1)} h)</div>
    <table>${rows}</table>${reasons}
  </div>`;
}

export default function MapView({ data, selectedId, onSelectRoute, hour, focus }) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const truckRef = useRef(null);
  const popupRef = useRef(null);
  const dataRef = useRef(data);
  const onSelectRef = useRef(onSelectRoute);
  const [ready, setReady] = useState(false);

  dataRef.current = data;
  onSelectRef.current = onSelectRoute;

  // Road miles along each route's geometry, for placing the truck marker.
  const cumByRoute = useMemo(() => (data ? data.routes.map((r) => cumulativeMiles(r.geometry)) : []), [data]);

  // --- create the map once -------------------------------------------------
  useEffect(() => {
    const map = new maplibregl.Map({
      container: containerRef.current,
      style: BASE_STYLE,
      center: [-98.5, 39.5],
      zoom: 3.4,
      attributionControl: { compact: true },
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
    popupRef.current = new maplibregl.Popup({ closeButton: true, maxWidth: '280px' });

    const el = document.createElement('div');
    el.className = 'truck-marker';
    el.textContent = '🚚';
    truckRef.current = new maplibregl.Marker({ element: el });

    map.on('load', () => {
      addLayers(map);

      map.on('click', 'checkpoints', (e) => {
        const f = e.features[0];
        const route = dataRef.current.routes[f.properties.route];
        const cp = route.checkpoints[f.properties.index];
        onSelectRef.current(route.id);
        popupRef.current.setLngLat([cp.lon, cp.lat]).setHTML(popupHtml(route, cp)).addTo(map);
      });
      map.on('click', 'routes-line', (e) => {
        if (map.queryRenderedFeatures(e.point, { layers: ['checkpoints'] }).length) return;
        onSelectRef.current(e.features[0].properties.id);
      });
      for (const layer of ['checkpoints', 'routes-line']) {
        map.on('mouseenter', layer, () => { map.getCanvas().style.cursor = 'pointer'; });
        map.on('mouseleave', layer, () => { map.getCanvas().style.cursor = ''; });
      }
      setReady(true);
    });

    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
      setReady(false);
    };
  }, []);

  // --- new plan: push data into sources (once per plan) --------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    popupRef.current.remove();
    if (!data) {
      ['heat', 'routes', 'checkpoints'].forEach((s) => map.getSource(s).setData(EMPTY));
      truckRef.current.remove();
      return;
    }

    const { points, frames } = data.heatmap;
    map.getSource('heat').setData({
      type: 'FeatureCollection',
      features: points.map((coordinates, i) => {
        const properties = {};
        frames.forEach((frame, h) => { if (frame[i] != null) properties[`h${h}`] = frame[i]; });
        return { type: 'Feature', geometry: { type: 'Point', coordinates }, properties };
      }),
    });
    map.getSource('routes').setData({
      type: 'FeatureCollection',
      features: data.routes.map((r) => ({
        type: 'Feature',
        properties: { id: r.id },
        geometry: { type: 'LineString', coordinates: r.geometry },
      })),
    });
    map.getSource('checkpoints').setData({
      type: 'FeatureCollection',
      features: data.routes.flatMap((r) => r.checkpoints.map((cp) => ({
        type: 'Feature',
        properties: { route: r.id, index: cp.index, level: cp.risk ? cp.risk.level : -1 },
        geometry: { type: 'Point', coordinates: [cp.lon, cp.lat] },
      }))),
    });
    const [w, s, e, n] = data.bbox;
    map.fitBounds([[w, s], [e, n]], { padding: { top: 60, bottom: 140, left: 60, right: 60 }, duration: 800 });
    truckRef.current.setLngLat(data.routes[0].geometry[0]).addTo(map);
  }, [ready, data]);

  // --- selected route: restyle only (no data upload) -----------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map || !data) return;
    const isSel = ['==', ['get', 'id'], selectedId];
    map.setPaintProperty('routes-line', 'line-width', ['case', isSel, 6, 3]);
    map.setPaintProperty('routes-line', 'line-opacity', ['case', isSel, 1, 0.45]);
    map.setPaintProperty('routes-casing', 'line-width', ['case', isSel, 10, 5]);
    map.setLayoutProperty('routes-line', 'line-sort-key', ['case', isSel, 10, 0]);
    map.setLayoutProperty('routes-casing', 'line-sort-key', ['case', isSel, 10, 0]);
    const cpSel = ['==', ['get', 'route'], selectedId];
    map.setPaintProperty('checkpoints', 'circle-radius', ['case', cpSel, 6, 3.5]);
    map.setPaintProperty('checkpoints', 'circle-opacity', ['case', cpSel, 1, 0.55]);
    map.setPaintProperty('checkpoints', 'circle-stroke-opacity', ['case', cpSel, 1, 0.4]);
    map.setLayoutProperty('checkpoints', 'circle-sort-key', ['case', cpSel, 10, 0]);
  }, [ready, data, selectedId]);

  // --- forecast hour: swap which precomputed frame is painted --------------
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map || !data) return;
    const prop = `h${hour}`;
    map.setPaintProperty('heat', 'circle-color', heatColorExpr(prop));
    map.setPaintProperty('heat', 'circle-opacity', heatOpacityExpr(prop));

    const route = data.routes[selectedId];
    const departureOffsetH = (new Date(data.request.departure) - new Date(data.heatmap.start)) / 3600_000;
    const { position, status } = truckPositionAt(route, cumByRoute[selectedId], hour - departureOffsetH);
    truckRef.current.setLngLat(position);
    truckRef.current.getElement().dataset.status = status;
  }, [ready, data, hour, selectedId, cumByRoute]);

  // --- fly to a checkpoint picked in the side panel ------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map || !data || !focus) return;
    const route = data.routes[focus.routeId];
    const cp = route.checkpoints[focus.index];
    map.flyTo({ center: [cp.lon, cp.lat], zoom: Math.max(map.getZoom(), 8), duration: 700 });
    popupRef.current.setLngLat([cp.lon, cp.lat]).setHTML(popupHtml(route, cp)).addTo(map);
  }, [ready, data, focus]);

  return (
    <div className="map-wrap">
      <div ref={containerRef} className="map" />
      <div className="legend">
        <div className="legend-title">Risk</div>
        {LEVELS.map((name, i) => (
          <div key={name} className="legend-row">
            <span className="swatch" style={{ background: LEVEL_COLORS[i] }} />
            {name}
          </div>
        ))}
        <div className="legend-row muted">Shaded area = forecast at slider time</div>
      </div>
    </div>
  );
}
