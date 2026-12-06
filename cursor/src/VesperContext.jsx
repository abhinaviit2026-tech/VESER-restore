/**
 * VesperContext — exposes the shared bridge state + a send() to the whole app.
 * Backed by the module-level singleton in vesperSocket.js, so both the Orb
 * (App.jsx) and the chat (ChatPage.jsx) read the same live connection.
 */
import { createContext, useContext, useEffect, useState } from 'react';
import { subscribe, send as socketSend, request as socketRequest, acquire, getState } from './vesperSocket.js';

const VesperContext = createContext({
  state: 'idle', amplitude: 0, status: '', connected: false,
  send: async () => { throw new Error('offline'); },
  request: async () => { throw new Error('offline'); },
});

export function VesperProvider({ children }) {
  const [snap, setSnap] = useState(getState);

  useEffect(() => {
    const release = acquire();          // open (or reuse) the socket
    const unsub = subscribe(setSnap);   // live state updates
    return () => { unsub(); release(); };
  }, []);

  const value = { ...snap, send: socketSend, request: socketRequest };
  return <VesperContext.Provider value={value}>{children}</VesperContext.Provider>;
}

export function useVesper() {
  return useContext(VesperContext);
}
