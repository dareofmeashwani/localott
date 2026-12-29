import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useWatchlist } from '../context/WatchlistContext'
import PlaylistCard from '../components/PlaylistCard'
import ConfirmDialog from '../components/ConfirmDialog'
import VideoPickerModal from '../components/VideoPickerModal'
import styles from './Playlists.module.css'

// ── Main page ──────────────────────────────────────────────────────────────────

export default function Playlists() {
  const [autoPlaylists, setAutoPlaylists] = useState([])
  const [nerPlaylists,  setNerPlaylists]  = useState([])
  const [userPlaylists, setUserPlaylists] = useState([])
  const [loading, setLoading]             = useState(true)
  const [detailPlaylist, setDetailPlaylist] = useState(null) // editing mode

  // Create modal state
  const [showCreate, setShowCreate] = useState(false)
  const [createTitle, setCreateTitle] = useState('')
  const [creating, setCreating]       = useState(false)
  const createInputRef                = useRef(null)

  const loadAll = () => {
    setLoading(true)
    Promise.all([api.getPlaylists(), api.getUserPlaylists()])
      .then(([autoRes, userRes]) => {
        setAutoPlaylists(autoRes.playlists || [])
        setNerPlaylists(autoRes.ner_playlists || [])
        setUserPlaylists(userRes.playlists || [])
      })
      .catch(console.error)
      .finally(() => setLoading(false))
  }

  useEffect(() => { loadAll() }, [])

  useEffect(() => {
    if (!showCreate) return
    setTimeout(() => createInputRef.current?.focus(), 60)
  }, [showCreate])

  useEffect(() => {
    if (!showCreate) return
    const h = (e) => { if (e.key === 'Escape') setShowCreate(false) }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [showCreate])

  const handleCreate = async () => {
    const title = createTitle.trim()
    if (!title) return
    setCreating(true)
    try {
      const pl = await api.createUserPlaylist(title)
      setUserPlaylists(prev => [pl, ...prev])
      setShowCreate(false)
      setCreateTitle('')
      setDetailPlaylist(pl)
    } catch (e) {
      console.error(e)
    } finally {
      setCreating(false)
    }
  }

  // When detail saves come back, sync the list
  const handleDetailUpdate = (updated) => {
    setDetailPlaylist(updated)
    setUserPlaylists(prev => prev.map(p => p.id === updated.id ? updated : p))
  }

  const handleDetailDelete = (id) => {
    setUserPlaylists(prev => prev.filter(p => p.id !== id))
    setDetailPlaylist(null)
  }

  // ── Detail view ──────────────────────────────────────────────────────────────
  if (detailPlaylist) {
    return (
      <PlaylistEditor
        playlist={detailPlaylist}
        onBack={() => setDetailPlaylist(null)}
        onUpdate={handleDetailUpdate}
        onDelete={handleDetailDelete}
      />
    )
  }

  // ── Grid view ────────────────────────────────────────────────────────────────
  const total = autoPlaylists.length + nerPlaylists.length + userPlaylists.length

  return (
    <main className={`page ${styles.page}`}>

      {/* Page header */}
      <div className={styles.header}>
        <div className={styles.headerLeft}>
          <div className={styles.iconWrap}><PlaylistIcon size={22} /></div>
          <div>
            <h1 className={styles.heading}>Playlists</h1>
            {!loading && total > 0 && (
              <p className={styles.sub}>{total} playlist{total !== 1 ? 's' : ''}</p>
            )}
          </div>
        </div>
        <button className={styles.newBtn} onClick={() => setShowCreate(true)}>
          <PlusIcon />
          New Playlist
        </button>
      </div>

      {/* Loading skeletons */}
      {loading ? (
        <div className={styles.grid}>
          {Array.from({ length: 8 }).map((_, i) => (
            <div key={i} className={styles.skeletonCard} style={{ animationDelay: `${i * 60}ms` }} />
          ))}
        </div>
      ) : (
        <>
          {/* User playlists section */}
          {userPlaylists.length > 0 && (
            <section className={styles.section}>
              <h2 className={styles.sectionTitle}>
                <PersonIcon /> Your Playlists
                <span className={styles.sectionCount}>{userPlaylists.length}</span>
              </h2>
              <div className={styles.grid}>
                {userPlaylists.map(pl => (
                  <UserPlaylistCard
                    key={pl.id}
                    playlist={pl}
                    onClick={() => setDetailPlaylist(pl)}
                    onDelete={(id) => setUserPlaylists(prev => prev.filter(p => p.id !== id))}
                  />
                ))}
              </div>
            </section>
          )}

          {/* Empty user section */}
          {userPlaylists.length === 0 && (
            <div className={styles.userEmpty}>
              <p>You haven't created any playlists yet.</p>
              <button className={styles.newBtn} onClick={() => setShowCreate(true)}>
                <PlusIcon /> Create your first playlist
              </button>
            </div>
          )}

          {/* Auto-detected playlists */}
          {autoPlaylists.length > 0 && (
            <section className={styles.section}>
              <h2 className={styles.sectionTitle}>
                <SparkleIcon /> Auto-detected
                <span className={styles.sectionCount}>{autoPlaylists.length}</span>
              </h2>
              <div className={styles.grid}>
                {autoPlaylists.map(pl => (
                  <PlaylistCard key={pl.id} playlist={pl} />
                ))}
              </div>
            </section>
          )}

          {/* NER cross-folder series playlists */}
          {nerPlaylists.length > 0 && (
            <section className={styles.section}>
              <h2 className={styles.sectionTitle}>
                <NerIcon /> Series &amp; Franchises
                <span className={styles.sectionCount}>{nerPlaylists.length}</span>
              </h2>
              <div className={styles.grid}>
                {nerPlaylists.map(pl => (
                  <PlaylistCard key={pl.id} playlist={pl} />
                ))}
              </div>
            </section>
          )}

          {/* Fully empty state */}
          {total === 0 && (
            <div className={styles.empty}>
              <div className={styles.emptyIcon}><PlaylistIcon size={48} /></div>
              <h2 className={styles.emptyTitle}>No playlists yet</h2>
              <p className={styles.emptySub}>
                Create a playlist manually, or playlists will be auto-detected when
                a folder contains videos with similar names.
              </p>
            </div>
          )}
        </>
      )}

      {/* Create playlist modal */}
      {showCreate && (
        <div className={styles.createOverlay} onMouseDown={() => setShowCreate(false)}>
          <div className={styles.createModal} onMouseDown={e => e.stopPropagation()}>
            <div className={styles.createHead}>
              <PlaylistIcon size={16} />
              <span>New Playlist</span>
              <button className={styles.createClose} onClick={() => setShowCreate(false)}>
                <CloseIcon />
              </button>
            </div>
            <div className={styles.createBody}>
              <input
                ref={createInputRef}
                className={styles.createInput}
                placeholder="Playlist name…"
                value={createTitle}
                onChange={e => setCreateTitle(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && handleCreate()}
                maxLength={120}
              />
            </div>
            <div className={styles.createFoot}>
              <button className={styles.createCancelBtn} onClick={() => setShowCreate(false)}>Cancel</button>
              <button
                className={styles.createConfirmBtn}
                onClick={handleCreate}
                disabled={!createTitle.trim() || creating}
              >
                {creating ? 'Creating…' : 'Create'}
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  )
}

// ── User Playlist Card ─────────────────────────────────────────────────────────

function UserPlaylistCard({ playlist, onClick, onDelete }) {
  const [menuOpen, setMenuOpen] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [deleting, setDeleting]           = useState(false)
  const menuRef                           = useRef(null)
  const [imgFailed, setImgFailed]         = useState(false)

  const { ids, toggle, addAll } = useWatchlist()
  const allSaved = playlist.videos?.length > 0 && playlist.videos.every(v => ids.has(v.id))

  const toggleSave = (e) => {
    e.stopPropagation()
    if (allSaved) {
      playlist.videos.forEach(v => toggle(v.id))
    } else {
      addAll((playlist.videos || []).map(v => v.id))
    }
  }

  useEffect(() => {
    if (!menuOpen) return
    const h = (e) => { if (!menuRef.current?.contains(e.target)) setMenuOpen(false) }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [menuOpen])

  const handleDelete = async () => {
    setDeleting(true)
    try {
      await api.deleteUserPlaylist(playlist.id)
      onDelete(playlist.id)
    } catch (e) {
      console.error(e)
    } finally {
      setDeleting(false)
      setConfirmDelete(false)
    }
  }

  const thumb = playlist.thumbnail_id

  return (
    <>
      <div className={`${styles.uCard}`} onClick={onClick} role="button" tabIndex={0}
        onKeyDown={e => e.key === 'Enter' && onClick()}>
        <div className={styles.uThumb}>
          {thumb && !imgFailed ? (
            <img src={api.thumbnailUrl(thumb)} alt={playlist.title} loading="lazy"
              onError={() => setImgFailed(true)} />
          ) : (
            <div className={styles.uPlaceholder}><PlaylistIcon size={28} /></div>
          )}
          <div className={styles.uOverlay}>
            <div className={styles.uPlayRing}>
              <svg width="20" height="20" viewBox="0 0 24 24" fill="white"><polygon points="5,3 19,12 5,21"/></svg>
            </div>
          </div>
          <span className={styles.uBadge}>{playlist.video_count} video{playlist.video_count !== 1 ? 's' : ''}</span>
          <span className={styles.uTag}>Custom</span>
          {playlist.videos?.length > 0 && (
            <button
              className={`${styles.uWlBtn} ${allSaved ? styles.uWlBtnActive : ''}`}
              onClick={toggleSave}
              title={allSaved ? 'Remove all from Watchlist' : 'Save all to Watchlist'}
            >
              <BookmarkIcon filled={allSaved} />
            </button>
          )}
        </div>
        <div className={styles.uInfo}>
          <p className={styles.uTitle}>{playlist.title}</p>
          <p className={styles.uSub}>{playlist.video_count} video{playlist.video_count !== 1 ? 's' : ''}</p>
        </div>

        {/* ⋮ menu */}
        <div ref={menuRef} className={styles.uMenuWrap} onClick={e => e.stopPropagation()}>
          <button
            className={`${styles.uMenuBtn} ${menuOpen ? styles.uMenuBtnActive : ''}`}
            onClick={() => setMenuOpen(v => !v)}
            title="More options"
          >
            <DotsIcon />
          </button>
          {menuOpen && (
            <div className={styles.uMenu}>
              <button className={styles.uMenuItem} onClick={() => { setMenuOpen(false); onClick() }}>
                <EditIcon /> Edit
              </button>
              <button className={`${styles.uMenuItem} ${styles.uMenuItemDanger}`}
                onClick={() => { setMenuOpen(false); setConfirmDelete(true) }}>
                <TrashIcon /> Delete
              </button>
            </div>
          )}
        </div>
      </div>

      <ConfirmDialog
        open={confirmDelete}
        title="Delete Playlist"
        message={`Delete "${playlist.title}"? The videos inside won't be affected.`}
        confirmLabel="Delete"
        busy={deleting}
        onConfirm={handleDelete}
        onCancel={() => setConfirmDelete(false)}
      />
    </>
  )
}

// ── Playlist Editor (detail view) ─────────────────────────────────────────────

function PlaylistEditor({ playlist, onBack, onUpdate, onDelete }) {
  const navigate                          = useNavigate()
  const [title, setTitle]                 = useState(playlist.title)
  const [editingTitle, setEditingTitle]   = useState(false)
  const [savingTitle, setSavingTitle]     = useState(false)
  const [videos, setVideos]               = useState(playlist.videos || [])
  const [showPicker, setShowPicker]       = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [deleting, setDeleting]           = useState(false)
  const titleInputRef                     = useRef(null)

  // Drag-and-drop state
  const [dragIdx, setDragIdx]       = useState(null)
  const [dragOverIdx, setDragOverIdx] = useState(null)

  useEffect(() => {
    if (editingTitle) titleInputRef.current?.select()
  }, [editingTitle])

  const saveTitle = async () => {
    const t = title.trim() || playlist.title
    setTitle(t)
    setEditingTitle(false)
    if (t === playlist.title) return
    setSavingTitle(true)
    try {
      const updated = await api.updateUserPlaylist(playlist.id, t)
      onUpdate(updated)
    } catch (e) { console.error(e) }
    finally { setSavingTitle(false) }
  }

  const moveUp = async (idx) => {
    if (idx === 0) return
    const next = [...videos];
    [next[idx - 1], next[idx]] = [next[idx], next[idx - 1]]
    setVideos(next)
    try {
      const updated = await api.reorderUserPlaylist(playlist.id, next.map(v => v.id))
      onUpdate(updated)
    } catch (e) { console.error(e) }
  }

  const moveDown = async (idx) => {
    if (idx === videos.length - 1) return
    const next = [...videos];
    [next[idx], next[idx + 1]] = [next[idx + 1], next[idx]]
    setVideos(next)
    try {
      const updated = await api.reorderUserPlaylist(playlist.id, next.map(v => v.id))
      onUpdate(updated)
    } catch (e) { console.error(e) }
  }

  const removeVideo = async (videoId) => {
    const next = videos.filter(v => v.id !== videoId)
    setVideos(next)
    try {
      const updated = await api.removeFromUserPlaylist(playlist.id, videoId)
      onUpdate(updated)
    } catch (e) { console.error(e) }
  }

  const handleAddVideos = async (videoIds) => {
    try {
      const updated = await api.addToUserPlaylist(playlist.id, videoIds)
      setVideos(updated.videos || [])
      onUpdate(updated)
    } catch (e) { console.error(e) }
  }

  const handleDelete = async () => {
    setDeleting(true)
    try {
      await api.deleteUserPlaylist(playlist.id)
      onDelete(playlist.id)
    } catch (e) { console.error(e) }
    finally { setDeleting(false) }
  }

  // ── Drag handlers ────────────────────────────────────────────────────────────
  const handleDragStart = (idx) => {
    setDragIdx(idx)
  }

  const handleDragOver = (e, idx) => {
    e.preventDefault()
    if (idx !== dragIdx) setDragOverIdx(idx)
  }

  const handleDrop = async (idx) => {
    if (dragIdx === null || dragIdx === idx) {
      setDragIdx(null)
      setDragOverIdx(null)
      return
    }
    const next = [...videos]
    const [moved] = next.splice(dragIdx, 1)
    next.splice(idx, 0, moved)
    setVideos(next)
    setDragIdx(null)
    setDragOverIdx(null)
    try {
      const updated = await api.reorderUserPlaylist(playlist.id, next.map(v => v.id))
      onUpdate(updated)
    } catch (e) { console.error(e) }
  }

  const handleDragEnd = () => {
    setDragIdx(null)
    setDragOverIdx(null)
  }

  // ────────────────────────────────────────────────────────────────────────────

  const playAll = () => {
    if (!videos.length) return
    navigate(`/watch/${videos[0].id}`, {
      state: {
        playlist: { id: playlist.id, title, videos, currentIndex: 0 },
      },
    })
  }

  const existingIds = new Set(videos.map(v => v.id))

  return (
    <main className={`page ${styles.page}`}>
      {/* Top bar */}
      <div className={styles.editorTopBar}>
        <button className={styles.backBtn} onClick={onBack}>
          <ChevronLeftIcon /> Back
        </button>
        <div className={styles.editorActions}>
          {videos.length > 0 && (
            <button className={styles.playAllBtn} onClick={playAll}>
              <PlayIcon /> Play all
            </button>
          )}
          <button className={styles.addVideosBtn} onClick={() => setShowPicker(true)}>
            <PlusIcon /> Add Videos
          </button>
          <button
            className={`${styles.deletePlBtn}`}
            onClick={() => setConfirmDelete(true)}
            title="Delete playlist"
          >
            <TrashIcon />
          </button>
        </div>
      </div>

      {/* Title */}
      <div className={styles.editorHeader}>
        <div className={styles.editorIconWrap}><PlaylistIcon size={22} /></div>
        <div className={styles.editorTitleWrap}>
          {editingTitle ? (
            <input
              ref={titleInputRef}
              className={styles.titleInput}
              value={title}
              onChange={e => setTitle(e.target.value)}
              onBlur={saveTitle}
              onKeyDown={e => { if (e.key === 'Enter') saveTitle(); if (e.key === 'Escape') { setTitle(playlist.title); setEditingTitle(false) } }}
              maxLength={120}
            />
          ) : (
            <h1 className={styles.editorTitle} onClick={() => setEditingTitle(true)} title="Click to rename">
              {title}
              <span className={styles.editTitleHint}><EditIcon /></span>
              {savingTitle && <span className={styles.savingHint}>saving…</span>}
            </h1>
          )}
          <p className={styles.editorSub}>{videos.length} video{videos.length !== 1 ? 's' : ''}</p>
        </div>
      </div>

      {/* Video list */}
      {videos.length === 0 ? (
        <div className={styles.editorEmpty}>
          <div className={styles.emptyIcon}><VideoEmptyIcon /></div>
          <p>No videos yet.</p>
          <button className={styles.addVideosBtn} onClick={() => setShowPicker(true)}>
            <PlusIcon /> Add Videos
          </button>
        </div>
      ) : (
        <ul className={styles.videoList}>
          {videos.map((video, idx) => (
            <VideoRow
              key={video.id}
              video={video}
              idx={idx}
              total={videos.length}
              isDragging={dragIdx === idx}
              isDragOver={dragOverIdx === idx && dragIdx !== idx}
              onDragStart={() => handleDragStart(idx)}
              onDragOver={(e) => handleDragOver(e, idx)}
              onDrop={() => handleDrop(idx)}
              onDragEnd={handleDragEnd}
              onMoveUp={() => moveUp(idx)}
              onMoveDown={() => moveDown(idx)}
              onRemove={() => removeVideo(video.id)}
              onPlay={() => navigate(`/watch/${video.id}`, {
                state: { playlist: { id: playlist.id, title, videos, currentIndex: idx } }
              })}
            />
          ))}
        </ul>
      )}

      <VideoPickerModal
        open={showPicker}
        existingIds={existingIds}
        onAdd={handleAddVideos}
        onClose={() => setShowPicker(false)}
      />

      <ConfirmDialog
        open={confirmDelete}
        title="Delete Playlist"
        message={`Delete "${title}"? The videos inside won't be affected.`}
        confirmLabel="Delete"
        busy={deleting}
        onConfirm={handleDelete}
        onCancel={() => setConfirmDelete(false)}
      />
    </main>
  )
}

// ── Video row in editor ────────────────────────────────────────────────────────

function VideoRow({ video, idx, total, isDragging, isDragOver, onDragStart, onDragOver, onDrop, onDragEnd, onMoveUp, onMoveDown, onRemove, onPlay }) {
  const [imgFailed, setImgFailed] = useState(false)

  return (
    <li
      className={`${styles.videoRow} ${isDragging ? styles.vrDragging : ''} ${isDragOver ? styles.vrDragOver : ''}`}
      draggable
      onDragStart={onDragStart}
      onDragOver={onDragOver}
      onDrop={onDrop}
      onDragEnd={onDragEnd}
    >
      <span className={styles.vrDragHandle} title="Drag to reorder"><DragHandleIcon /></span>
      <span className={styles.vrIndex}>{idx + 1}</span>
      <button className={styles.vrThumb} onClick={onPlay} title="Play">
        {!imgFailed ? (
          <img src={api.thumbnailUrl(video.id)} alt="" loading="lazy"
            onError={() => setImgFailed(true)} />
        ) : (
          <div className={styles.vrThumbPlaceholder}><PlayIcon /></div>
        )}
        <div className={styles.vrThumbOverlay}><PlayIcon /></div>
      </button>
      <div className={styles.vrInfo}>
        <span className={styles.vrTitle}>{video.title}</span>
        {video.duration != null && <span className={styles.vrMeta}>{fmtDuration(video.duration)}</span>}
      </div>
      <div className={styles.vrControls}>
        <button className={styles.vrBtn} onClick={onMoveUp} disabled={idx === 0} title="Move up">
          <ChevronUpIcon />
        </button>
        <button className={styles.vrBtn} onClick={onMoveDown} disabled={idx === total - 1} title="Move down">
          <ChevronDownIcon />
        </button>
        <button className={`${styles.vrBtn} ${styles.vrRemoveBtn}`} onClick={onRemove} title="Remove">
          <CloseIcon />
        </button>
      </div>
    </li>
  )
}

function fmtDuration(s) {
  if (!s) return ''
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = Math.floor(s % 60)
  return h > 0 ? `${h}:${String(m).padStart(2,'0')}:${String(ss).padStart(2,'0')}` : `${m}:${String(ss).padStart(2,'0')}`
}

// ── Icons ──────────────────────────────────────────────────────────────────────

function PlaylistIcon({ size = 18 }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><rect x="2" y="4" width="9" height="9" rx="1"/><rect x="2" y="15" width="9" height="5" rx="1" opacity="0.5"/><line x1="14" y1="6" x2="22" y2="6"/><line x1="14" y1="10" x2="22" y2="10"/><line x1="14" y1="16" x2="22" y2="16"/><line x1="14" y1="20" x2="22" y2="20"/></svg>
}
function PlusIcon() {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
}
function CloseIcon() {
  return <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
}
function EditIcon() {
  return <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>
}
function TrashIcon() {
  return <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14H6L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4h6v2"/></svg>
}
function DotsIcon() {
  return <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><circle cx="12" cy="5" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="12" cy="19" r="1.5"/></svg>
}
function PlayIcon() {
  return <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><polygon points="5,3 19,12 5,21"/></svg>
}
function ChevronLeftIcon() {
  return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"><polyline points="15 18 9 12 15 6"/></svg>
}
function ChevronUpIcon() {
  return <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"><polyline points="18 15 12 9 6 15"/></svg>
}
function ChevronDownIcon() {
  return <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"><polyline points="6 9 12 15 18 9"/></svg>
}
function PersonIcon() {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>
}
function SparkleIcon() {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>
}
function NerIcon() {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><circle cx="12" cy="12" r="3"/><path d="M3 12h3M18 12h3M12 3v3M12 18v3"/><path d="M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/></svg>
}
function VideoEmptyIcon() {
  return <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"><polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/></svg>
}
function BookmarkIcon({ filled }) {
  return <svg width="13" height="13" viewBox="0 0 24 24" fill={filled ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>
}
function DragHandleIcon() {
  return (
    <svg width="12" height="16" viewBox="0 0 12 16" fill="currentColor">
      <circle cx="4" cy="3"  r="1.4"/>
      <circle cx="4" cy="8"  r="1.4"/>
      <circle cx="4" cy="13" r="1.4"/>
      <circle cx="8" cy="3"  r="1.4"/>
      <circle cx="8" cy="8"  r="1.4"/>
      <circle cx="8" cy="13" r="1.4"/>
    </svg>
  )
}
