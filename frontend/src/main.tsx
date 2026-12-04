import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import './index.css'
import { reloadOnce } from './utils/chunkReload'

// Vite fires this when a page chunk's dependencies can't be preloaded, typically because a new
// deployment replaced them. Reload once to pick up the new build; otherwise let the error surface.
window.addEventListener('vite:preloadError', (event) => {
  if (reloadOnce()) event.preventDefault()
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
