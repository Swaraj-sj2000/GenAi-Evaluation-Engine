import { useEffect, useState } from 'react'
import LoginPage from './components/LoginPage'
import RegisterPage from './components/RegisterPage'
import Dashboard from './components/Dashboard'

function App() {
  const [token, setToken] = useState(() => localStorage.getItem('eval_engine_token'))
  const [mode, setMode] = useState('login')
  const [infoMessage, setInfoMessage] = useState('')

  const handleLoginSuccess = (receivedToken) => {
    setToken(receivedToken)
  }

  const handleLogout = () => {
    setToken(null)
    setMode('login')
    setInfoMessage('')
  }

  useEffect(() => {
    if (token) {
      localStorage.setItem('eval_engine_token', token)
    } else {
      localStorage.removeItem('eval_engine_token')
    }
  }, [token])

  useEffect(() => {
    const expireSession = (event) => {
      if (event.detail.authorization !== `Bearer ${token}`) return
      setToken(null)
      setMode('login')
      setInfoMessage('Your session has expired. Please sign in again.')
    }
    window.addEventListener('eval-engine:session-expired', expireSession)
    return () => window.removeEventListener('eval-engine:session-expired', expireSession)
  }, [token])

  const handleRegisterSuccess = () => {
    setMode('login')
    setInfoMessage('Account created successfully. Please sign in.')
  }

  return (
    <div className="app-shell">
      {!token ? (
        mode === 'login' ? (
          <LoginPage
            onLoginSuccess={handleLoginSuccess}
            onSwitchMode={setMode}
            infoMessage={infoMessage}
          />
        ) : (
          <RegisterPage
            onRegisterSuccess={handleRegisterSuccess}
            onSwitchMode={setMode}
          />
        )
      ) : (
        <Dashboard token={token} onLogout={handleLogout} />
      )}
    </div>
  )
}

export default App
