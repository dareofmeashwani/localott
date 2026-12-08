import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import styles from './VideoPickerModal.module.css'

export default function VideoPickerModal({ open, existingIds = new Set(), onAdd, onClose }) {
  const [allVideos, setAllVideos]   = useState([])
  const [loading, setLoading]       = useState(false)
  const [query, setQuery]           = useState('')
  const [selected, setSelected]     = useState(new Set())
  const searchRef                   = useRef(null)

  useEffect(() => {
    if (!open) return
    setQuery('')
    setSelected(new Set())
    setLoading(true)
    api.getVideos({ limit: 1000 })
      .then(res => setAllVideos(res.videos || []))
      .catch(() => {})
      .finally(() => setLoading(false))
    setTimeout(() => searchRef.current?.focus(), 60)
  }, [open])

  useEffect(() => {
    if (!open) return
    const h = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [open, onClose])

  const filtered = query
    ? allVideos.filter(v => v.title.toLowerCase().includes(query.toLowerCase()))
    : allVideos

  const toggle = (id) => {
    setSelected(prev => {
      const next = new Set(prev)
      if (next.has(id)) { next.delete(id) } else { next.add(id) }
      return next
    })
  }

  const toggleAll = () => {
    const pickable = filtered.filter(v => !existingIds.has(v.id)).map(v => v.id)
    const allPicked = pickable.every(id => selected.has(id))
    setSelected(prev => {
      const next = new Set(prev)
      if (allPicked) pickable.forEach(id => next.delete(id))
      else pickable.forEach(id => next.add(id))
      return next
    })
  }

  const handleAdd = () => {
    if (selected.size === 0) return
    onAdd([...selected])
    onClose()
  }

  if (!open) return null

  const pickable = filtered.filter(v => !existingIds.has(v.id))
  const allPicked = pickable.length > 0 && pickable.every(v => selected.has(v.id))

  return (
    <div className={styles.overlay} onMouseDown={onClose}>
      <div className={styles.modal} onMouseDown={e => e.stopPropagation()}>

        {/* Header */}
        <div className={styles.head}>
          <div className={styles.headLeft}>
            <VideoIcon />
            <span>Add Videos</span>
          </div>
          <button className={styles.closeBtn} onClick={onClose}><CloseIcon /></button>
        </div>

        {/* Search */}
        <div className={styles.searchRow}>
          <div className={styles.searchWrap}>
            <SearchIcon />
            <input
              ref={searchRef}
              className={styles.searchInput}
              placeholder="Search by title…"
              value={query}
              onChange={e => setQuery(e.target.value)}
              spellCheck={false}
            />
            {query && (
              <button className={styles.clearBtn} onClick={() => setQuery('')}><CloseIcon /></button>
            )}
          </div>
          {pickable.length > 0 && (
            <button className={styles.selectAllBtn} onClick={toggleAll}>
              {allPicked ? 'Deselect all' : `Select all (${pickable.length})`}
            </button>
          )}
        </div>

        {/* List */}
        <div className={styles.list}>
          {loading ? (
            <div className={styles.loadingMsg}>Loading videos…</div>
          ) : filtered.length === 0 ? (
            <div className={styles.emptyMsg}>No videos found</div>
          ) : filtered.map(video => {
            const added    = existingIds.has(video.id)
            const checked  = selected.has(video.id)
            return (
              <button
                key={video.id}
                className={`${styles.item} ${checked ? styles.itemChecked : ''} ${added ? styles.itemAdded : ''}`}
                onClick={() => !added && toggle(video.id)}
                disabled={added}
              >
                <span className={styles.thumb}>
                  <img
                    src={api.thumbnailUrl(video.id)}
                    alt=""
                    loading="lazy"
                    onError={e => { e.currentTarget.style.display = 'none' }}
                  />
                </span>
                <span className={styles.info}>
                  <span className={styles.itemTitle}>{video.title}</span>
                  {video.duration != null && (
                    <span className={styles.itemMeta}>{fmtDuration(video.duration)}</span>
                  )}
                </span>
                <span className={`${styles.check} ${checked ? styles.checkOn : ''} ${added ? styles.checkAdded : ''}`}>
                  {added ? <CheckIcon /> : checked ? <CheckIcon /> : null}
                </span>
              </button>
            )
          })}
        </div>

        {/* Footer */}
        <div className={styles.foot}>
          <span className={styles.selCount}>
            {selected.size > 0 ? `${selected.size} selected` : ''}
          </span>
          <button className={styles.cancelBtn} onClick={onClose}>Cancel</button>
          <button
            className={styles.addBtn}
            onClick={handleAdd}
            disabled={selected.size === 0}
          >
            Add {selected.size > 0 ? selected.size : ''} Video{selected.size !== 1 ? 's' : ''}
          </button>
        </div>
      </div>
    </div>
  )
}

function fmtDuration(s) {
  if (!s) return ''
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const ss = Math.floor(s % 60)
  return h > 0
    ? `${h}:${String(m).padStart(2,'0')}:${String(ss).padStart(2,'0')}`
    : `${m}:${String(ss).padStart(2,'0')}`
}

function SearchIcon() {
  return <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
}
function CloseIcon() {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
}
function VideoIcon() {
  return <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/></svg>
}
function CheckIcon() {
  return <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round"><polyline points="20 6 9 17 4 12"/></svg>
}
