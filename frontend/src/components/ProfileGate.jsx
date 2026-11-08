import { useState } from 'react'
import { api } from '../api'
import { useProfile } from '../context/ProfileContext'
import styles from './ProfileGate.module.css'

const AVATARS = ['🎬', '🎮', '🎵', '🦁', '🐺', '🦊', '🐉', '🌟', '🚀', '🎭', '🦄', '🎪']
const COLORS  = [
  '#7c3aed', '#2563eb', '#16a34a', '#dc2626',
  '#ea580c', '#db2777', '#0891b2', '#d97706',
]

export default function ProfileGate() {
  const { profiles, select, refresh } = useProfile()
  const [adding, setAdding]   = useState(false)
  const [name, setName]       = useState('')
  const [color, setColor]     = useState(COLORS[0])
  const [avatar, setAvatar]   = useState(AVATARS[0])
  const [busy, setBusy]       = useState(false)

  const handleSelect = async (id) => {
    await select(id)
  }

  const handleCreate = async (e) => {
    e.preventDefault()
    if (!name.trim()) return
    setBusy(true)
    try {
      const p = await api.createProfile({ name: name.trim(), color, avatar })
      await select(p.id)
    } catch (err) {
      console.error(err)
      setBusy(false)
    }
  }

  return (
    <div className={styles.gate}>
      <div className={styles.bg} />
      <div className={styles.content}>
        <div className={styles.logo}>▶ VedioKart</div>
        <h1 className={styles.heading}>Who's watching?</h1>
        <p className={styles.sub}>Select your profile to continue</p>

        {profiles.length > 0 && (
          <div className={styles.grid}>
            {profiles.map(p => (
              <button
                key={p.id}
                className={styles.card}
                onClick={() => handleSelect(p.id)}
              >
                <div className={styles.avatar} style={{ background: p.color }}>
                  {p.avatar}
                </div>
                <span className={styles.cardName}>{p.name}</span>
              </button>
            ))}
          </div>
        )}

        {profiles.length === 0 && !adding && (
          <p className={styles.empty}>No profiles yet. Create one below.</p>
        )}

        {adding ? (
          <form className={styles.createForm} onSubmit={handleCreate}>
            <h2 className={styles.createHeading}>New Profile</h2>
            <input
              className={styles.input}
              placeholder="Profile name"
              value={name}
              onChange={e => setName(e.target.value)}
              autoFocus
              maxLength={32}
            />
            <div className={styles.pickRow}>
              <div>
                <p className={styles.pickLabel}>Avatar</p>
                <div className={styles.emojiGrid}>
                  {AVATARS.map(em => (
                    <button
                      key={em}
                      type="button"
                      className={`${styles.emojiBtn} ${avatar === em ? styles.emojiBtnActive : ''}`}
                      onClick={() => setAvatar(em)}
                    >
                      {em}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <p className={styles.pickLabel}>Color</p>
                <div className={styles.colorRow}>
                  {COLORS.map(c => (
                    <button
                      key={c}
                      type="button"
                      className={`${styles.colorDot} ${color === c ? styles.colorDotActive : ''}`}
                      style={{ background: c }}
                      onClick={() => setColor(c)}
                    />
                  ))}
                </div>
              </div>
            </div>
            <div className={styles.createActions}>
              <button
                type="button"
                className={styles.cancelBtn}
                onClick={() => { setAdding(false); setName('') }}
              >
                Cancel
              </button>
              <button
                type="submit"
                className={styles.createBtn}
                disabled={!name.trim() || busy}
              >
                {busy ? 'Creating…' : 'Create & Continue'}
              </button>
            </div>
          </form>
        ) : (
          <button className={styles.addBtn} onClick={() => setAdding(true)}>
            <span className={styles.addPlus}>+</span> Add Profile
          </button>
        )}
      </div>
    </div>
  )
}
