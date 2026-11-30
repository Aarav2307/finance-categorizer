import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { MotionConfig } from 'framer-motion'
import '@fontsource-variable/inter/wght.css'
import '@fontsource-variable/fraunces/opsz.css'
import './index.css'
import App from './App.jsx'

// reducedMotion="user" makes every framer-motion animation follow the OS
// prefers-reduced-motion setting (PRODUCT.md); CSS motion is handled in index.css.
createRoot(document.getElementById('root')).render(
  <StrictMode>
    <MotionConfig reducedMotion="user">
      <App />
    </MotionConfig>
  </StrictMode>,
)
