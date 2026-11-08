import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { useProfile } from '../context/ProfileContext'
import styles from './ProfilesDialog.module.css'

const AVATARS = ['🎬', '🎮', '🎵', '🦁', '🐺', '🦊', '🐉', '🌟', '🚀', '🎭', '🦄', '🎪']
const COLORS = [
  { label: 'Purple', value: '#7c3aed' },
  { label: 'Blue',   value: '#2563eb' },
  { label: 'Green',  value: '#16a34a' },
  { label: 'Red',    value: '#dc2626' },
  { label: 'Orange', value: '#ea580c' },
  { label: 'Pink',   value: '#db2777' },
  { label: 'Cyan',   value: '#0891b2' },
  { label: 'Amber',  value: '#d97706' },
]

export default function ProfilesDialog({ open, onClose }) {
  const { profile: activeProfile, select, refresh } = useProfile()
  const [profiles, setProfiles] = useState([])
  const [creating, setCreating] = useState(false)
  const [newName, setNewName]   = useState('')
  const [newColor, setNewColor] = useState(COLORS[0].value)
  const [newAvatar, setNewAvatar] = useState(AVATARS[0])
  const [busy, setBusy] = useState(false)

  const loadProfiles = useCallback(async () => {
    try {
      const res = await api.getProfiles()
      setProfiles(res.profiles || [])
    } catch (e) {
      console.error(e)
    }
  }, [])

  useEffect(() => {
    if (!open) return
    loadProfiles()
    setCreating(false)
    setNewName('')
    setNewColor(COLORS[0].value)
    setNewAvatar(AVATARS[0])
  }, [open, loadProfiles])

  useEffect(() => {
    if (!open) return
    const handler = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [open, onClose])

  const handleSelect = async (pid) => {
    await select(pid)
    onClose()
  }

  const handleDelete = async (e, pid) => {
    e.stopPropagation()
    if (!window.confirm('Delete this profile? Watch progress and watchlist will be lost.')) return
    await api.deleteProfile(pid)
    await Promise.all([loadProfiles(), refresh()])
  }

  const handleCreate = async (e) => {
    e.preventDefault()
    if (!newName.trim()) return
    setBusy(true)
    try {
      await api.createProfile({ name: newName.trim(), color: newColor, avatar: newAvatar })
      await Promise.all([loadProfiles(), refresh()])
      setCreating(false)
      setNewName('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div
        className={`${styles.backdrop} ${open ? styles.backdropVisible : ''}`}
        onClick={onClose}
      />
      <div className={`${styles.dialog} ${open ? styles.dialogOpen : ''}`} role="dialog">
        <div className={styles.header}>
          <span className={styles.headerTitle}><PeopleIcon /> Profiles</span>
          <button className={styles.closeBtn} onClick={onClose}><CloseIcon /></button>
        </div>

        <p className={styles.subtitle}>
          Profiles are shared across all devices. Each device remembers its last selection.
        </p>

        <div className={styles.list}>
          {profiles.length === 0 && !creating && (
            <div className={styles.empty}>
              No profiles yet — create one to track watch progress and build a watchlist.
            </div>
          )}
          {profiles.map(p => (
            <div
              key={p.id}
              className={`${styles.profileRow} ${activeProfile?.id === p.id ? styles.profileRowActive : ''}`}
              onClick={() => handleSelect(p.id)}
            >
              <div className={styles.avatar} style={{ background: p.color }}>
                {p.avatar}
              </div>
              <div className={styles.profileInfo}>
                <span className={styles.profileName}>{p.name}</span>
                {activeProfile?.id === p.id && (
                  <span className={styles.activeBadge}>Active on this device</span>
                )}
              </div>
              {activeProfile?.id === p.id && (
                <span className={styles.checkmark}>✓</span>
              )}
              <button
                className={styles.deleteBtn}
                onClick={(e) => handleDelete(e, p.id)}
                title="Delete profile"
              >
                <TrashIcon />
              </button>
            </div>
          ))}
        </div>

        {creating ? (
          <form className={styles.createForm} onSubmit={handleCreate}>
            <h3 className={styles.createTitle}>New Profile</h3>
            <input
              className={styles.nameInput}
              placeholder="Profile name"
              value={newName}
              onChange={e => setNewName(e.target.value)}
              autoFocus
              maxLength={32}
            />
            <div className={styles.pickerLabel}>Avatar</div>
            <div className={styles.avatarPicker}>
              {AVATARS.map(em => (
                <button
                  key={em}
                  type="button"
                  className={`${styles.avatarOption} ${newAvatar === em ? styles.avatarSelected : ''}`}
                  onClick={() => setNewAvatar(em)}
                >
                  {em}
                </button>
              ))}
            </div>
            <div className={styles.pickerLabel}>Color</div>
            <div className={styles.colorPicker}>
              {COLORS.map(c => (
                <button
                  key={c.value}
                  type="button"
                  className={`${styles.colorOption} ${newColor === c.value ? styles.colorSelected : ''}`}
                  style={{ background: c.value }}
                  onClick={() => setNewColor(c.value)}
                  title={c.label}
                />
              ))}
            </div>
            <div className={styles.createActions}>
              <button type="button" className={styles.cancelBtn} onClick={() => setCreating(false)}>
                Cancel
              </button>
              <button type="submit" className={styles.createBtn} disabled={!newName.trim() || busy}>
                {busy ? 'Creating…' : 'Create Profile'}
              </button>
            </div>
          </form>
        ) : (
          <button className={styles.addBtn} onClick={() => setCreating(true)}>
            <span className={styles.addPlus}>+</span> Add Profile
          </button>
        )}
      </div>
    </>
  )
}

function PeopleIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/>
      <circle cx="9" cy="7" r="4"/>
      <path d="M23 21v-2a4 4 0 0 0-3-3.87"/>
      <path d="M16 3.13a4 4 0 0 1 0 7.75"/>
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
function TrashIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <polyline points="3 6 5 6 21 6"/>
      <path d="M19 6l-1 14H6L5 6"/>
      <path d="M10 11v6M14 11v6"/>
    </svg>
  )
}
