import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

// The public synthetic demo caches only its immutable application shell.
// Never cache authenticated APIs, clinical reports or retinal media.
if (import.meta.env.PROD && import.meta.env.VITE_PUBLIC_DEMO === 'true' && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => { navigator.serviceWorker.register('/sw.js').catch(() => {}); });
}
