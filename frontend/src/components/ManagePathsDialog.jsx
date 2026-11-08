import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import styles from './ManagePathsDialog.module.css'

export default function ManagePathsDialog({ open, onClose }) {
  const [paths, setPaths] = useState([])
  const [originalPaths, setOriginalPaths] = useState([])
  const [input, setInput] = useState('')
  const [saving, setSaving] = useState(false)
  const [toast, setToast] = useState(null)
  const [showBrowser, setShowBrowser] = useState(false)
  const inputRef = useRef(null)

  useEffect(() => {
    if (!open) return
    setShowBrowser(false)
    setToast(null)
    api.getSettings().then(s => {
      const loaded = s.video_paths || []
      setPaths(loaded)
      setOriginalPaths(loaded)
    }).catch(() => {})
    setTimeout(() => inputRef.current?.focus(), 100)
  }, [open])

  useEffect(() => {
    if (!open) return
    const handler = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [open, onClose])

  const addPath = (p = input) => {
    const trimmed = p.trim()
    if (!trimmed || paths.includes(trimmed)) { setInput(''); return }
    setPaths(prev => [...prev, trimmed])
    setInput('')
    setShowBrowser(false)
  }

  const removePath = (i) => setPaths(prev => prev.filter((_, idx) => idx !== i))

  const isNew     = (p) => !originalPaths.includes(p)
  const hasChanges = paths.join('\n') !== originalPaths.join('\n')

  const save = async () => {
    setSaving(true)
    try {
      await api.saveSettings({ video_paths: paths })
      onClose()
    } catch {
      setToast({ type: 'error', msg: 'Failed to save — is the backend running?' })
      setTimeout(() => setToast(null), 4000)
    } finally {
      setSaving(false)
    }
  }

  if (!open) return null

  return (
    <div className={styles.overlay} onClick={e => e.target === e.currentTarget && onClose()}>
      <div className={styles.dialog}>
        {/* Header */}
        <div className={styles.header}>
          <div className={styles.headerLeft}>
            <FolderIcon />
            <h2 className={styles.title}>Manage Library Paths</h2>
          </div>
          <button className={styles.closeBtn} onClick={onClose}><CloseIcon /></button>
        </div>

        <div className={styles.body}>
          {/* Current paths */}
          <section className={styles.section}>
            <p className={styles.label}>Current Paths</p>
            {paths.length === 0 ? (
              <div className={styles.emptyPaths}>No paths added yet</div>
            ) : (
              <ul className={styles.pathList}>
                {paths.map((p, i) => (
                  <li key={i} className={styles.pathItem}>
                    <FolderSmIcon />
                    <span className={styles.pathText} title={p}>{p}</span>
                    {isNew(p) && <span className={styles.newBadge}>new</span>}
                    <button className={styles.removeBtn} onClick={() => removePath(i)} title="Remove">
                      <CloseIcon size={11} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* Add path */}
          <section className={styles.section}>
            <p className={styles.label}>Add Path</p>
            <div className={styles.addRow}>
              <input
                ref={inputRef}
                className={styles.pathInput}
                value={input}
                onChange={e => setInput(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && addPath()}
                placeholder="/Users/you/Movies"
                spellCheck={false}
              />
              <button
                className={styles.addBtn}
                onClick={() => addPath()}
                disabled={!input.trim()}
              >
                Add
              </button>
              <button
                className={`${styles.browseBtn} ${showBrowser ? styles.browseBtnActive : ''}`}
                onClick={() => setShowBrowser(v => !v)}
                title="Browse filesystem"
              >
                <BrowseIcon />
                Browse
              </button>
            </div>
          </section>

          {/* Filesystem browser */}
          {showBrowser && (
            <section className={styles.browserSection}>
              <DirectoryBrowser
                onSelect={(p) => { setInput(p); setShowBrowser(false); inputRef.current?.focus() }}
                onAdd={addPath}
              />
            </section>
          )}
        </div>

        {/* Footer */}
        <div className={styles.footer}>
          {toast && (
            <div className={`${styles.toast} ${styles[toast.type]}`}>
              {toast.type === 'success' ? <CheckIcon /> : <WarnIcon />}
              {toast.msg}
            </div>
          )}
          <div className={styles.footerActions}>
            <button className={styles.cancelBtn} onClick={onClose}>Cancel</button>
            <button className={styles.saveBtn} onClick={save} disabled={saving || !hasChanges}>
              {saving ? <><SpinnerIcon /> Saving...</> : <><SaveIcon /> Save Paths</>}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

// ── Directory Browser ─────────────────────────────────────────────────────────

function DirectoryBrowser({ onSelect, onAdd }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const navigate = (path) => {
    setLoading(true)
    setError(null)
    api.browseFs(path)
      .then(setData)
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
  }

  useEffect(() => { navigate('') }, [])

  const breadcrumbs = data
    ? data.path.split('/').filter(Boolean).reduce((acc, seg) => {
        const prev = acc[acc.length - 1]?.path || ''
        acc.push({ label: seg, path: prev + '/' + seg })
        return acc
      }, [{ label: '/', path: '/' }])
    : []

  return (
    <div className={styles.browser}>
      {/* Breadcrumbs */}
      <div className={styles.breadcrumbs}>
        {breadcrumbs.map((crumb, i) => (
          <span key={crumb.path} className={styles.breadcrumbItem}>
            {i > 0 && <span className={styles.breadcrumbSep}>›</span>}
            <button
              className={styles.breadcrumbBtn}
              onClick={() => navigate(crumb.path)}
            >
              {crumb.label}
            </button>
          </span>
        ))}
      </div>

      {/* Actions for current dir */}
      {data && (
        <div className={styles.currentDirRow}>
          <span className={styles.currentDirPath}>{data.path}</span>
          <button className={styles.selectBtn} onClick={() => onAdd(data.path)}>
            <PlusIcon /> Use This Folder
          </button>
        </div>
      )}

      {/* Directory listing */}
      <div className={styles.dirList}>
        {loading && (
          <div className={styles.browserLoading}>
            {[...Array(4)].map((_, i) => (
              <div key={i} className={styles.dirSkeleton} style={{ width: `${60 + i * 10}%` }} />
            ))}
          </div>
        )}
        {error && <p className={styles.browserError}>Could not read directory</p>}
        {!loading && data && data.entries.length === 0 && (
          <p className={styles.browserEmpty}>No subdirectories</p>
        )}
        {!loading && data?.entries.map(entry => (
          <div key={entry.path} className={styles.dirEntry}>
            <button className={styles.dirName} onClick={() => navigate(entry.path)}>
              <FolderSmIcon />
              <span>{entry.name}</span>
            </button>
            <button className={styles.selectBtn} onClick={() => onAdd(entry.path)}>
              <PlusIcon />
            </button>
          </div>
        ))}
      </div>

      {/* Navigate up */}
      {data?.parent && (
        <button className={styles.upBtn} onClick={() => navigate(data.parent)}>
          <UpIcon /> Up to parent
        </button>
      )}
    </div>
  )
}

// ── Icons ─────────────────────────────────────────────────────────────────────

function FolderIcon() {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>
}
function FolderSmIcon() {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>
}
function CloseIcon({ size = 15 }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
}
function BrowseIcon() {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>
}
function SaveIcon() {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17,21 17,13 7,13 7,21"/><polyline points="7,3 7,8 15,8"/></svg>
}
function CheckIcon() {
  return <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"><polyline points="20 6 9 17 4 12"/></svg>
}
function WarnIcon() {
  return <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
}
function PlusIcon() {
  return <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
}
function UpIcon() {
  return <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><polyline points="18 15 12 9 6 15"/></svg>
}
function SpinnerIcon() {
  return <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" style={{ animation: 'spin 0.7s linear infinite' }}><style>{`@keyframes spin{to{transform:rotate(360deg)}}`}</style><path d="M12 2a10 10 0 0 1 10 10" strokeLinecap="round"/></svg>
}
