import { useEffect, useRef, useState } from 'react';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { useVesper } from '../../VesperContext.jsx';
import './atlas.css';

const STYLE = {
  dark: 'https://tiles.openfreemap.org/styles/dark',
  light: 'https://tiles.openfreemap.org/styles/liberty',
};

export default function Atlas() {
  const mapElement = useRef(null);
  const map = useRef(null);
  const markers = useRef([]);
  const deviceMarkers = useRef([]);
  const { request, connected } = useVesper();
  const [theme, setTheme] = useState('dark');
  const [threeD, setThreeD] = useState(false);
  const [field, setField] = useState('destination');
  const [query, setQuery] = useState('');
  const [results, setResults] = useState([]);
  const [origin, setOrigin] = useState(null);
  const [destination, setDestination] = useState(null);
  const [mode, setMode] = useState('driving');
  const [route, setRoute] = useState(null);
  const [routeOptions, setRouteOptions] = useState([]);
  const [devices, setDevices] = useState([]);
  const [savedPlaces, setSavedPlaces] = useState({});
  const [savedName, setSavedName] = useState('');
  const [status, setStatus] = useState('Search for a starting point and destination.');

  useEffect(() => {
    if (!mapElement.current) return;
    const instance = new maplibregl.Map({ container: mapElement.current, style: STYLE[theme],
      center: [85.1376, 25.5941], zoom: 11, pitch: threeD ? 58 : 0,
      attributionControl: true, antialias: true });
    instance.addControl(new maplibregl.NavigationControl({ showCompass: true }), 'bottom-right');
    map.current = instance;
    return () => { instance.remove(); map.current = null; };
  }, []);

  useEffect(() => {
    const instance = map.current;
    if (!instance) return;
    instance.setStyle(STYLE[theme]);
  }, [theme]);

  useEffect(() => {
    const instance = map.current;
    if (!instance) return;
    instance.easeTo({ pitch: threeD ? 58 : 0, duration: 500 });
    const addBuildings = () => {
      if (!threeD || instance.getLayer('atlas-buildings')) return;
      if (!instance.getSource('openmaptiles')) return;
      instance.addLayer({ id: 'atlas-buildings', source: 'openmaptiles', 'source-layer': 'building',
        type: 'fill-extrusion', minzoom: 14, paint: {
          'fill-extrusion-color': theme === 'dark' ? '#38657a' : '#aebdcc',
          'fill-extrusion-height': ['coalesce', ['get', 'render_height'], ['get', 'height'], 5],
          'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], 0],
          'fill-extrusion-opacity': 0.72,
        } });
    };
    instance.on('style.load', addBuildings);
    if (instance.isStyleLoaded()) addBuildings();
    if (!threeD && instance.getLayer('atlas-buildings')) instance.removeLayer('atlas-buildings');
    return () => instance.off('style.load', addBuildings);
  }, [theme, threeD]);

  useEffect(() => {
    const instance = map.current;
    if (!instance) return;
    markers.current.forEach(marker => marker.remove());
    markers.current = [origin, destination].filter(Boolean).map((place, index) =>
      new maplibregl.Marker({ color: index === 0 && origin ? '#58e7f2' : '#fa6f8b' })
        .setLngLat([place.lon, place.lat]).addTo(instance));
    if (destination) instance.flyTo({ center: [destination.lon, destination.lat], zoom: 13 });
  }, [origin, destination]);

  useEffect(() => {
    const instance = map.current;
    if (!instance || !route) return;
    const draw = () => {
      const data = { type: 'Feature', properties: {}, geometry: route.geometry };
      if (instance.getSource('atlas-route')) instance.getSource('atlas-route').setData(data);
      else {
        instance.addSource('atlas-route', { type: 'geojson', data });
        instance.addLayer({ id: 'atlas-route-line', type: 'line', source: 'atlas-route',
          layout: { 'line-join': 'round', 'line-cap': 'round' },
          paint: { 'line-color': '#5ee9fa', 'line-width': 6, 'line-opacity': 0.9 } });
      }
      if (route.geometry.coordinates?.length > 1) {
        const bounds = route.geometry.coordinates.reduce((box, point) => box.extend(point),
          new maplibregl.LngLatBounds(route.geometry.coordinates[0], route.geometry.coordinates[0]));
        instance.fitBounds(bounds, { padding: 90, duration: 700 });
      }
    };
    instance.on('style.load', draw);
    if (instance.isStyleLoaded()) draw();
    return () => instance.off('style.load', draw);
  }, [route, theme]);

  useEffect(() => {
    const instance = map.current;
    if (!instance) return;
    deviceMarkers.current.forEach(marker => marker.remove());
    deviceMarkers.current = devices.filter(device => device.location).map(device =>
      new maplibregl.Marker({ color: '#8cffbd' })
        .setLngLat([device.location.lon, device.location.lat])
        .setPopup(new maplibregl.Popup().setText(`${device.name} · location shared`))
        .addTo(instance));
  }, [devices]);

  useEffect(() => {
    const timer = setTimeout(async () => {
      if (query.trim().length < 2) { setResults([]); return; }
      try {
        const response = await request('atlas_search', { query });
        setResults(response.places || []);
        setStatus(response.places?.length ? 'Select a place from the results.' : 'No place found.');
      } catch (error) { setStatus(`Search unavailable: ${error.message}`); }
    }, 500);
    return () => clearTimeout(timer);
  }, [query, request]);

  useEffect(() => {
    const poll = async () => {
      if (!connected) return;
      try { const response = await request('atlas_devices'); setDevices(response.devices || []); }
      catch { setDevices([]); }
    };
    poll();
    const timer = setInterval(poll, 6000);
    return () => clearInterval(timer);
  }, [connected, request]);

  useEffect(() => {
    if (!connected) return;
    request('atlas_saved_places').then(response => setSavedPlaces(response.places || {})).catch(() => {});
  }, [connected, request]);

  const selectPlace = place => {
    if (field === 'origin') setOrigin(place);
    else setDestination(place);
    setResults([]); setQuery(''); setRoute(null); setRouteOptions([]);
  };
  const calculate = async () => {
    if (!origin || !destination) { setStatus('Choose both the starting point and destination.'); return; }
    setStatus('Calculating route…');
    try {
      const response = await request('atlas_route', { locations: [origin, destination], mode });
      setRouteOptions(response.routes || []);
      setRoute(response.routes?.[0] || null);
      setStatus(`${response.routes?.length || 0} route options from Valhalla`);
    } catch (error) { setStatus(`Route unavailable: ${error.message}`); }
  };
  const sendToPhone = async device => {
    try {
      const response = await request('atlas_send_route', { device_id: device.id,
        locations: [origin, destination], mode, selected_route: Math.max(0, routeOptions.indexOf(route)) });
      setStatus(response.connected ? `Route sent to ${device.name}.` : `Route queued for ${device.name}.`);
    } catch (error) { setStatus(`Phone sync failed: ${error.message}`); }
  };
  const saveDestination = async () => {
    if (!destination || !savedName.trim()) return;
    try {
      const response = await request('atlas_save_place', { name: savedName.trim(), place: destination });
      setSavedPlaces(places => ({ ...places, [savedName.trim()]: response.place }));
      setSavedName(''); setStatus('Place saved and synced with Android.');
    } catch (error) { setStatus(`Could not save place: ${error.message}`); }
  };
  const removePlace = async name => {
    try {
      await request('atlas_delete_place', { name });
      setSavedPlaces(places => { const next = { ...places }; delete next[name]; return next; });
    } catch (error) { setStatus(`Could not delete place: ${error.message}`); }
  };

  return <div className="atlas-page">
    <div ref={mapElement} className="atlas-map" aria-label="VESPER Atlas map" />
    <aside className="atlas-panel">
      <div className="atlas-brand"><span>VESPER</span> ATLAS <small>OPEN MAPS</small></div>
      <div className="atlas-field-toggle">
        <button className={field === 'origin' ? 'active' : ''} onClick={() => setField('origin')}>Start</button>
        <button className={field === 'destination' ? 'active' : ''} onClick={() => setField('destination')}>Destination</button>
      </div>
      <input value={query} onChange={event => setQuery(event.target.value)}
        placeholder={`Search ${field}…`} aria-label={`Search ${field}`} />
      {!!results.length && <div className="atlas-results">{results.map((place, index) =>
        <button key={`${place.id}-${index}`} onClick={() => selectPlace(place)}>
          <strong>{place.name}</strong><small>{place.label}</small></button>)}</div>}
      <div className="atlas-stop"><small>FROM</small><span>{origin?.label || 'Select a starting point'}</span></div>
      <div className="atlas-stop"><small>TO</small><span>{destination?.label || 'Select a destination'}</span></div>
      <div className="atlas-modes">{['driving', 'walking', 'cycling'].map(value =>
        <button key={value} className={mode === value ? 'active' : ''} onClick={() => { setMode(value); setRoute(null); setRouteOptions([]); }}>{value}</button>)}</div>
      <button className="atlas-primary" onClick={calculate}>Calculate route</button>
      {routeOptions.length > 1 && <div className="atlas-alternatives">{routeOptions.map((option, index) =>
        <button key={index} className={route === option ? 'active' : ''} onClick={() => setRoute(option)}>
          Route {index + 1} · {option.distance_km.toFixed(1)} km</button>)}</div>}
      {route && <div className="atlas-route-summary"><b>{route.distance_km.toFixed(1)} km</b>
        <span>{Math.round(route.duration_sec / 60)} min · {mode}</span>
        <div className="atlas-directions">{route.instructions.slice(0, 8).map((step, index) =>
          <p key={index}>{index + 1}. {step.text}</p>)}</div></div>}
      <div className="atlas-saved"><small>SAVED PLACES</small>
        <div className="atlas-save-row"><input value={savedName} onChange={event => setSavedName(event.target.value)}
          placeholder="Name this destination" aria-label="Saved place name" />
          <button onClick={saveDestination} disabled={!destination || !savedName.trim()}>Save</button></div>
        {Object.entries(savedPlaces).map(([name, place]) => <div className="atlas-saved-item" key={name}>
          <button onClick={() => { setDestination(place); setRoute(null); }}>{name}</button>
          <button aria-label={`Delete ${name}`} onClick={() => removePlace(name)}>×</button>
        </div>)}
      </div>
      <div className="atlas-devices"><small>PAIRED DEVICES</small>{devices.map(device =>
        <button key={device.id} disabled={!route} onClick={() => sendToPhone(device)}>
          {device.connected ? '●' : '○'} {device.name} · {device.location ? 'GPS sharing · ' : ''}Send route</button>)}</div>
      <p className="atlas-status" role="status">{status}</p>
      <small className="atlas-credit">© OpenStreetMap contributors · OpenFreeMap · Photon · Valhalla</small>
    </aside>
    <div className="atlas-map-controls">
      <button onClick={() => setThreeD(!threeD)}>{threeD ? '2D' : '3D'} VIEW</button>
      <button onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>{theme === 'dark' ? 'LIGHT' : 'DARK'}</button>
    </div>
  </div>;
}
