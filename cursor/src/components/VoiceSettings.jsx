import { useState } from 'react';
import { useVesper } from '../VesperContext.jsx';

export default function VoiceSettings({ output, ready, loadError, onChange, visual, onSleep, powerState }) {
  const { connected } = useVesper();
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  async function changeOutput(event) {
    setSaving(true);
    setMessage('');
    setError('');
    try {
      await onChange(event.target.value);
      setMessage('Saved for your next voice session.');
    } catch (err) {
      setError(`Voice could not be saved: ${err.message}`);
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="cc-panel cc-voice" aria-labelledby="voice-settings-title">
      <h3 id="voice-settings-title">Voice</h3>
      <label htmlFor="voice-output">Vesper’s speaking voice</label>
      <select id="voice-output" value={output} onChange={changeOutput}
        disabled={!connected || !ready || saving} aria-describedby="voice-output-status">
        <option value="gemini">Gemini Live · Aoede · Nexia</option>
        <option value="sapi">Windows SAPI · Default system voice</option>
        <option value="fish">Fish Audio · Saarthi</option>
      </select>
      <p id="voice-output-status" role="status">
        {saving ? 'Saving…' : !connected ? 'Connect to Vesper to change its voice.'
          : message || 'Voice changes apply when you start a new session.'}
      </p>
      {(loadError || error) && <p className="cc-error" role="alert">{loadError || error}</p>}
      <div className="cc-voice-preview" inert aria-hidden="true">{visual}</div>
      <button className="cc-sleep" type="button" onClick={onSleep} disabled={Boolean(powerState)}>
        {powerState === 'sleeping' ? 'Wake word active' : 'Sleep Vesper'}
      </button>
    </section>
  );
}
