import { useState, useEffect, useRef, lazy, Suspense } from 'react'
import { BrowserRouter, Routes, Route } from 'react-router-dom'
import { ProfileProvider } from './context/ProfileContext'
import { useProfile } from './context/ProfileContext'
import { WatchlistProvider } from './context/WatchlistContext'
import { api } from './api'
import Navbar from './components/Navbar'
import SettingsPanel from './components/SettingsPanel'
import ManagePathsDialog from './components/ManagePathsDialog'
import ProfilesDialog from './components/ProfilesDialog'
import ProfileGate from './components/ProfileGate'

const Home      = lazy(() => import('./pages/Home'))
const Browse    = lazy(() => import('./pages/Browse'))
const Watch     = lazy(() => import('./pages/Watch'))
const Search    = lazy(() => import('./pages/Search'))
const Watchlist = lazy(() => import('./pages/Watchlist'))
const Playlists = lazy(() => import('./pages/Playlists'))
const Downloads = lazy(() => import('./pages/Downloads'))

const toastStyle = {
  position: 'fixed',
  bottom: '28px',
  left: '50%',
  transform: 'translateX(-50%)',
  background: 'rgba(20,18,32,0.96)',
  border: '1px solid rgba(139,92,246,0.35)',
  backdropFilter: 'blur(16px)',
  color: '#e2e0ff',
  padding: '11px 22px',
  borderRadius: '12px',
  fontSize: '0.88rem',
  fontWeight: 500,
  zIndex: 9999,
  display: 'flex',
  alignItems: 'center',
  gap: '9px',
  boxShadow: '0 8px 32px rgba(0,0,0,0.5)',
  animation: 'fadeUp 0.25s ease both',
  whiteSpace: 'nowrap',
}

function AppContent() {
  const { loading, needsSelection } = useProfile()
  const [settingsOpen, setSettingsOpen]       = useState(false)
  const [managePathsOpen, setManagePathsOpen] = useState(false)
  const [profilesOpen, setProfilesOpen]       = useState(false)
  const [scanToast, setScanToast]             = useState(false)
  const [scanning, setScanning]               = useState(false)
  const [scanCount, setScanCount]             = useState(0)
  const pollRef                               = useRef(null)

  // Poll scan status every 30s when idle, every 3s while a scan is active.
  // Pauses when the tab is hidden, resumes immediately on visibility.
  useEffect(() => {
    const tick = async () => {
      if (document.hidden) return
      try {
        const res = await api.getScanStatus()
        setScanning(res.scanning)
        setScanCount(res.videos_found ?? 0)
        pollRef.current = setTimeout(tick, res.scanning ? 3000 : 30000)
      } catch {
        pollRef.current = setTimeout(tick, 30000)
      }
    }
    tick()
    const onVisible = () => {
      clearTimeout(pollRef.current)
      tick()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      clearTimeout(pollRef.current)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [])

  const handleRescan = async () => {
    if (scanning) return
    await api.refresh()
    setScanning(true)
    setScanToast(true)
    setTimeout(() => setScanToast(false), 4000)
  }

  if (loading) {
    return (
      <div style={{
        minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center'
      }}>
        <div style={{
          width: 48, height: 48, borderRadius: '50%',
          background: 'var(--grad)',
          animation: 'pulseGlow 1.5s ease-in-out infinite',
        }} />
      </div>
    )
  }

  if (needsSelection) return <ProfileGate />

  return (
    <>
      <Navbar
        onSettings={() => setSettingsOpen(true)}
        onProfiles={() => setProfilesOpen(true)}
      />
      <SettingsPanel
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onManagePaths={() => setManagePathsOpen(true)}
        onRescan={handleRescan}
        scanning={scanning}
      />
      <ManagePathsDialog
        open={managePathsOpen}
        onClose={() => setManagePathsOpen(false)}
      />
      <ProfilesDialog
        open={profilesOpen}
        onClose={() => setProfilesOpen(false)}
      />
      <Suspense fallback={null}>
        <Routes>
          <Route path="/" element={<Home scanning={scanning} scanCount={scanCount} />} />
          <Route path="/browse" element={<Browse />} />
          <Route path="/watch/:id" element={<Watch />} />
          <Route path="/search" element={<Search />} />
          <Route path="/watchlist" element={<Watchlist />} />
          <Route path="/playlists" element={<Playlists />} />
          <Route path="/downloads" element={<Downloads />} />
        </Routes>
      </Suspense>
      {scanToast && (
        <div style={toastStyle}>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#a78bfa" strokeWidth="2.5" strokeLinecap="round">
            <polyline points="1 4 1 10 7 10" /><path d="M3.51 15a9 9 0 1 0 .49-5" />
          </svg>
          Rescanning library in the background…
        </div>
      )}
    </>
  )
}

export default function App() {
  return (
    <ProfileProvider>
      <BrowserRouter>
        <WatchlistProvider>
          <AppContent />
        </WatchlistProvider>
      </BrowserRouter>
    </ProfileProvider>
  )
}
