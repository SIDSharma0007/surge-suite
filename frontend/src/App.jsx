import React from 'react'
import { BrowserRouter as Router, Routes, Route } from 'react-router-dom'
import { ThemeProvider } from './context/ThemeContext'
import { AuthProvider } from './context/AuthContext'
import { SurgeTransitionProvider } from './context/SurgeTransitionContext'
import ProtectedRoute from './components/ProtectedRoute'
import Welcome from './pages/Welcome.jsx'
import Landing from './pages/Landing.jsx'
import Login from './pages/Login.jsx'
import Register from './pages/Register.jsx'
import Dashboard from './pages/Dashboard.jsx'
import NotFound from './pages/NotFound.jsx'

function App() {
  return (
    <ThemeProvider>
      <Router>
        <AuthProvider>
          <SurgeTransitionProvider>
            <Routes>
              <Route path="/" element={<Welcome />} />
              <Route path="/authenticate" element={<Landing />} />
              <Route path="/login" element={<Login />} />
              <Route path="/register" element={<Register />} />
              <Route 
                path="/dashboard" 
                element={
                  <ProtectedRoute>
                    <Dashboard />
                  </ProtectedRoute>
                } 
              />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </SurgeTransitionProvider>
        </AuthProvider>
      </Router>
    </ThemeProvider>
  )
}

export default App
