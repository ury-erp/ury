import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { initI18n } from './i18n'
import { initPrinting } from '@ury/core'

// The key file is optional and never committed: see Printer Setup in SETUP.md.
const keyFiles = import.meta.glob<{ privateKey?: string }>('../privateKey.{js,ts}', { eager: true })
initPrinting({
  signKey: (import.meta.env.VITE_QZ_SIGN_KEY || Object.values(keyFiles)[0]?.privateKey || '').trim(),
})

initI18n().then(() => {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
})

  