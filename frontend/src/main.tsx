import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './app/App'
import LoginGate from './app/LoginGate'
import TestPage from './dev/TestPage'
import './styles.css'

// Keep the existing app untouched at "/", and expose the agent test page at
// "/test". Vite's dev server serves index.html for both paths.
const path = window.location.pathname.replace(/\/+$/, '') || '/'
const Root = path === '/test' ? TestPage : App

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <LoginGate>
      <Root />
    </LoginGate>
  </React.StrictMode>,
)
