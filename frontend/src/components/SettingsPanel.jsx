import { useEffect, useState } from 'react'
import { api } from '../api'
import styles from './SettingsPanel.module.css'

const MENU_ITEMS = [
  {
    id: 'manage-paths',
    icon: <FolderIcon />,
    label: 'Manage Library Paths',
    desc: 'Add or remove video source directories',
  },
  {
    id: 'rescan',
    icon: <RescanIcon />,
    label: 'Rescan Library',
    desc: 'Re-index all video files in the background',
  },
]

export default function SettingsPanel({ open, onClose, onManagePaths, onRescan, scanning }) {
  useEffect(() => {
    if (!open) return
    const handler = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [open, onClose])

  const handleItem = (id) => {
    if (id === 'rescan' && scanning) return
    onClose()
    if (id === 'manage-paths') onManagePaths()
    if (id === 'rescan') onRescan?.()
  }

  return (
    <>
      <div
        className={`${styles.backdrop} ${open ? styles.backdropVisible : ''}`}
        onClick={onClose}
      />
      <aside className={`${styles.panel} ${open ? styles.panelOpen : ''}`}>
        <div className={styles.header}>
          <div className={styles.headerLeft}>
            <GearIcon />
            <span className={styles.title}>Settings</span>
          </div>
          <button className={styles.closeBtn} onClick={onClose}>
            <CloseIcon />
          </button>
        </div>

        <nav className={styles.menu}>
          {MENU_ITEMS.map(item => {
            const isRescanDisabled = item.id === 'rescan' && scanning
            return (
              <button
                key={item.id}
                className={`${styles.menuItem} ${isRescanDisabled ? styles.menuItemDisabled : ''}`}
                onClick={() => handleItem(item.id)}
                disabled={isRescanDisabled}
              >
                <span className={styles.menuIcon}>
                  {item.id === 'rescan' && scanning ? <SpinnerIcon /> : item.icon}
                </span>
                <span className={styles.menuText}>
                  <span className={styles.menuLabel}>{item.label}</span>
                  <span className={styles.menuDesc}>
                    {item.id === 'rescan' && scanning ? 'Scan in progress…' : item.desc}
                  </span>
                </span>
                {!isRescanDisabled && <ChevronIcon />}
              </button>
            )
          })}
        </nav>

        <DownloadDirSection open={open} />
        <YtCookiesSection open={open} />
      </aside>
    </>
  )
}

// ── Download location section ──────────────────────────────────────────────

function DownloadDirSection({ open }) {
  const [path, setPath] = useState('')
  const [isDefault, setIsDefault] = useState(true)
  const [status, setStatus] = useState('idle') // idle | saving | saved | error
  const [errMsg, setErrMsg] = useState('')

  const load = () => {
    api.getDownloadDir()
      .then(d => {
        setPath(d.path || '')
        setIsDefault(!!d.is_default)
      })
      .catch(() => {})
  }

  useEffect(() => {
    if (!open) return
    load()
  }, [open])

  const persist = async (value) => {
    setStatus('saving')
    setErrMsg('')
    try {
      const res = await api.saveDownloadDir(value)
      setPath(res.path || '')
      setIsDefault(!!res.is_default)
      setStatus('saved')
      setTimeout(() => setStatus('idle'), 2000)
    } catch (e) {
      setErrMsg(e.message)
      setStatus('error')
      setTimeout(() => setStatus('idle'), 3000)
    }
  }

  return (
    <div className={styles.ytSection}>
      <div className={styles.ytSectionTitle}>
        <DownloadIcon />
        <span>Download Location</span>
      </div>
      <p className={styles.ytSectionDesc}>
        Where torrents, YouTube videos, direct links and uploads are saved.
      </p>
      <div className={styles.ytField}>
        <label className={styles.ytLabel}>
          Folder path
          {isDefault && <span className={styles.ytOptional}>(default)</span>}
        </label>
        <input
          className={styles.ytInput}
          type="text"
          placeholder="/Users/you/Movies/LocalOtt"
          value={path}
          onChange={e => setPath(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && persist(path.trim())}
          spellCheck={false}
        />
      </div>
      {status === 'error' && errMsg && (
        <p className={styles.ytSectionDesc} style={{ color: '#f87171', marginTop: 0 }}>
          {errMsg}
        </p>
      )}
      <div style={{ display: 'flex', gap: 8 }}>
        <button
          className={`${styles.ytSaveBtn} ${status === 'saved' ? styles.ytSaveBtnSaved : status === 'error' ? styles.ytSaveBtnError : ''}`}
          onClick={() => persist(path.trim())}
          disabled={status === 'saving'}
        >
          {status === 'saving' ? 'Saving…' : status === 'saved' ? 'Saved!' : status === 'error' ? 'Error' : 'Save'}
        </button>
        {!isDefault && (
          <button
            className={styles.ytSaveBtn}
            style={{ background: 'var(--glass)' }}
            onClick={() => persist('')}
            disabled={status === 'saving'}
          >
            Reset to default
          </button>
        )}
      </div>
    </div>
  )
}

// ── YouTube Auth section ───────────────────────────────────────────────────

const BROWSERS = [
  { value: '',        label: 'None (no cookies)' },
  { value: 'chrome',  label: 'Chrome' },
  { value: 'firefox', label: 'Firefox' },
  { value: 'safari',  label: 'Safari' },
  { value: 'edge',    label: 'Edge' },
  { value: 'opera',   label: 'Opera' },
  { value: 'brave',   label: 'Brave' },
]

function YtCookiesSection({ open }) {
  const [browser, setBrowser] = useState('')
  const [file, setFile] = useState('')
  const [status, setStatus] = useState('idle') // idle | saving | saved | error

  useEffect(() => {
    if (!open) return
    api.getYtCookies()
      .then(ck => { setBrowser(ck.browser || ''); setFile(ck.file || '') })
      .catch(() => {})
  }, [open])

  const save = async () => {
    setStatus('saving')
    try {
      await api.saveYtCookies({ browser, file })
      setStatus('saved')
      setTimeout(() => setStatus('idle'), 2000)
    } catch {
      setStatus('error')
      setTimeout(() => setStatus('idle'), 2500)
    }
  }

  return (
    <div className={styles.ytSection}>
      <div className={styles.ytSectionTitle}>
        <YoutubeIcon />
        <span>YouTube Authentication</span>
      </div>
      <p className={styles.ytSectionDesc}>
        Required when YouTube blocks downloads with "sign in to confirm" errors.
      </p>
      <div className={styles.ytField}>
        <label className={styles.ytLabel}>Browser cookies</label>
        <select className={styles.ytSelect} value={browser} onChange={e => setBrowser(e.target.value)}>
          {BROWSERS.map(b => <option key={b.value} value={b.value}>{b.label}</option>)}
        </select>
      </div>
      <div className={styles.ytField}>
        <label className={styles.ytLabel}>Cookies file <span className={styles.ytOptional}>(overrides browser)</span></label>
        <input
          className={styles.ytInput}
          type="text"
          placeholder="/path/to/cookies.txt"
          value={file}
          onChange={e => setFile(e.target.value)}
          spellCheck={false}
        />
      </div>
      <button
        className={`${styles.ytSaveBtn} ${status === 'saved' ? styles.ytSaveBtnSaved : status === 'error' ? styles.ytSaveBtnError : ''}`}
        onClick={save}
        disabled={status === 'saving'}
      >
        {status === 'saving' ? 'Saving…' : status === 'saved' ? 'Saved!' : status === 'error' ? 'Error' : 'Save'}
      </button>
    </div>
  )
}

function GearIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <circle cx="12" cy="12" r="3"/>
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>
    </svg>
  )
}
function FolderIcon() {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>
    </svg>
  )
}
function RescanIcon() {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <polyline points="1 4 1 10 7 10" /><path d="M3.51 15a9 9 0 1 0 .49-5" />
    </svg>
  )
}
function SpinnerIcon() {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"
      style={{ animation: 'spin 0.8s linear infinite' }}>
      <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
      <path d="M12 2a10 10 0 0 1 10 10" strokeLinecap="round"/>
    </svg>
  )
}
function CloseIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
      <line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>
    </svg>
  )
}
function ChevronIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <polyline points="9 18 15 12 9 6"/>
    </svg>
  )
}
function YoutubeIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
      <path d="M23.5 6.2a3 3 0 0 0-2.1-2.1C19.5 3.5 12 3.5 12 3.5s-7.5 0-9.4.6a3 3 0 0 0-2.1 2.1C0 8.1 0 12 0 12s0 3.9.5 5.8a3 3 0 0 0 2.1 2.1c1.9.6 9.4.6 9.4.6s7.5 0 9.4-.6a3 3 0 0 0 2.1-2.1C24 15.9 24 12 24 12s0-3.9-.5-5.8zM9.75 15.5v-7l6.25 3.5-6.25 3.5z"/>
    </svg>
  )
}
function DownloadIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
      <polyline points="7 10 12 15 17 10"/>
      <line x1="12" y1="15" x2="12" y2="3"/>
    </svg>
  )
}
