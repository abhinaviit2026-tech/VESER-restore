import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import { VesperProvider } from './VesperContext.jsx';
import './index.css';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <VesperProvider>
      <App />
    </VesperProvider>
  </StrictMode>
);
