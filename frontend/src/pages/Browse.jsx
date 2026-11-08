import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { useProfile } from '../context/ProfileContext'
import { useWatchlist } from '../context/WatchlistContext'
import styles from './Browse.module.css'

function fmtDur(s) {
  if (!s) return null
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = Math.floor(s % 60)
  return h > 0 ? `${h}:${String(m).padStart(2,'0')}:${String(sec).padStart(2,'0')}` : `${m}:${String(sec).padStart(2,'0')}`
}
function fmtSize(mb) { return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB` }

export default function Browse() {
  const [searchParams, setSearchParams] = useSearchParams()
  const navigate = useNavigate()
  const path = searchParams.get('path') || ''
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [expanded, setExpanded] = useState(new Set())
  const { profile } = useProfile()
  const { ids: wlIds, toggle: wlToggle, addAll: wlAddAll } = useWatchlist()

  useEffect(() => {
    setLoading(true)
    setError(null)
    setExpanded(new Set())
    api.browseLibrary(path)
      .then(res => { setData(res); setLoading(false) })
      .catch(e => { setError(e.message); setLoading(false) })
  }, [path])

  const goTo = (newPath) => {
    setSearchParams(newPath ? { path: newPath } : {})
    window.scrollTo(0, 0)
  }

  const playPlaylist = (pl, index = 0) => {
    navigate(`/watch/${pl.videos[index].id}`, {
      state: { playlist: { id: pl.id, title: pl.title, videos: pl.videos, currentIndex: index } },
    })
  }

  const toggleExpand = (id) => setExpanded(prev => {
    const next = new Set(prev)
    next.has(id) ? next.delete(id) : next.add(id)
    return next
  })

  const isRoot    = !path
  const folders   = data?.entries.filter(e => e.type === 'folder')   || []
  const playlists = data?.entries.filter(e => e.type === 'playlist') || []
  const videos    = data?.entries.filter(e => e.type === 'video')    || []
  const dirName   = isRoot ? null : path.split('/').filter(Boolean).pop()

  const hasContent = folders.length > 0 || playlists.length > 0 || videos.length > 0

  return (
    <main className={`page ${styles.page}`}>
      {/* ── Header ─────────────────────────────────────────────── */}
      <div className={styles.header}>
        <div className={styles.headerLeft}>
          {!isRoot && (
            <button
              className={styles.backBtn}
              onClick={() => goTo(data?.parent ?? '')}
              title="Go up"
            >
              <BackIcon />
            </button>
          )}
          <div className={styles.titleBlock}>
            <h1 className={styles.heading}>
              {isRoot
                ? <><span className="grad-text">Library</span> Explorer</>
                : dirName}
            </h1>
            {!isRoot && <Breadcrumb path={path} libraryRoot={data?.library_root} onNavigate={goTo} />}
          </div>
        </div>
        {hasContent && (
          <div className={styles.stats}>
            {folders.length > 0 && (
              <span className={styles.statBadge}>
                <FolderCountIcon /> {folders.length} folder{folders.length !== 1 ? 's' : ''}
              </span>
            )}
            {playlists.length > 0 && (
              <span className={styles.statBadge}>
                <PlaylistCountIcon /> {playlists.length} playlist{playlists.length !== 1 ? 's' : ''}
              </span>
            )}
            {videos.length > 0 && (
              <span className={styles.statBadge}>
                <VideoCountIcon /> {videos.length} video{videos.length !== 1 ? 's' : ''}
              </span>
            )}
          </div>
        )}
      </div>

      {/* ── Body ───────────────────────────────────────────────── */}
      {loading && <Skeleton />}

      {error && (
        <div className={styles.errorState}>
          <span className={styles.errorIcon}>⚠</span>
          <p>Could not load directory</p>
          <code>{error}</code>
        </div>
      )}

      {!loading && !error && data?.entries.length === 0 && (
        <div className={styles.emptyState}>
          <span className={styles.emptyIcon}>📂</span>
          <p>{isRoot ? 'No library paths configured. Add paths in Settings → Manage Library Paths.' : 'Nothing here.'}</p>
        </div>
      )}

      {!loading && !error && hasContent && (
        <div className={styles.explorer}>
          {/* ── Folders ── */}
          {folders.length > 0 && (
            <div className={styles.group}>
              {folders.map(f => (
                <div
                  key={f.path}
                  className={styles.folderRow}
                  role="button"
                  tabIndex={0}
                  onClick={() => goTo(f.path)}
                  onKeyDown={e => (e.key === 'Enter' || e.key === ' ') && goTo(f.path)}
                >
                  <FolderIcon name={f.name} />
                  <span className={styles.rowName}>{f.is_root ? f.path : f.name}</span>
                  {profile && f.has_videos && <FolderWlBtn path={f.path} addAll={wlAddAll} />}
                  <ChevronIcon />
                </div>
              ))}
            </div>
          )}

          {/* ── Playlists ── */}
          {playlists.length > 0 && (
            <div className={styles.group}>
              {playlists.map(pl => (
                <div key={pl.id} className={styles.playlistGroup}>
                  {/* Playlist header row */}
                  <div className={styles.playlistRow}>
                    <button
                      className={styles.playlistExpand}
                      onClick={() => toggleExpand(pl.id)}
                      title={expanded.has(pl.id) ? 'Collapse' : 'Expand'}
                    >
                      <PlaylistIcon />
                    </button>
                    <VideoThumb video={pl.videos[0]} />
                    <div className={styles.videoInfo}>
                      <span className={styles.rowName}>{pl.title}</span>
                      <span className={styles.playlistMeta}>
                        <span className={styles.plBadge}>{pl.video_count} videos</span>
                        {pl.videos[0]?.extension && (
                          <span className={`${styles.badge} ${styles.extBadge}`}>
                            {pl.videos[0].extension.toUpperCase()}
                          </span>
                        )}
                      </span>
                    </div>
                    {profile && (
                      <button
                        className={`${styles.wlRowBtn} ${pl.videos.every(v => wlIds.has(v.id)) ? styles.wlRowBtnActive : ''}`}
                        onClick={() => wlAddAll(pl.videos.map(v => v.id))}
                        title="Save all to Watchlist"
                      >
                        <BookmarkSvg filled={pl.videos.every(v => wlIds.has(v.id))} />
                        <span>{pl.videos.every(v => wlIds.has(v.id)) ? 'Saved' : 'Save all'}</span>
                      </button>
                    )}
                    <button
                      className={styles.playAllBtn}
                      onClick={() => playPlaylist(pl)}
                      title="Play all"
                    >
                      <PlayAllIcon /> Play All
                    </button>
                    <button
                      className={`${styles.expandChevron} ${expanded.has(pl.id) ? styles.expandChevronOpen : ''}`}
                      onClick={() => toggleExpand(pl.id)}
                      title={expanded.has(pl.id) ? 'Collapse' : 'Expand'}
                    >
                      <ChevronIcon />
                    </button>
                  </div>

                  {/* Expanded: individual video rows */}
                  {expanded.has(pl.id) && (
                    <div className={styles.playlistVideos}>
                      {pl.videos.map((v, i) => (
                        <div
                          key={v.id}
                          className={styles.plVideoRow}
                          role="button"
                          tabIndex={0}
                          onClick={() => playPlaylist(pl, i)}
                          onKeyDown={e => (e.key === 'Enter' || e.key === ' ') && playPlaylist(pl, i)}
                        >
                          <span className={styles.plIndex}>{i + 1}</span>
                          <VideoThumb video={v} />
                          <div className={styles.videoInfo}>
                            <span className={styles.rowName}>{v.title}</span>
                            <span className={styles.videoFile}>{v.filename || v.name}</span>
                          </div>
                          <div className={styles.videoBadges}>
                            {v.duration && <span className={styles.badge}>{fmtDur(v.duration)}</span>}
                            {v.size_mb != null && (
                              <span className={`${styles.badge} ${styles.sizeBadge}`}>{fmtSize(v.size_mb)}</span>
                            )}
                            {profile && (
                              <button
                                className={`${styles.wlRowBtn} ${wlIds.has(v.id) ? styles.wlRowBtnActive : ''}`}
                                onClick={e => { e.stopPropagation(); wlToggle(v.id) }}
                                title={wlIds.has(v.id) ? 'Remove from Watchlist' : 'Add to Watchlist'}
                              >
                                <BookmarkSvg filled={wlIds.has(v.id)} />
                              </button>
                            )}
                          </div>
                          <PlayArrow />
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* ── Individual videos ── */}
          {videos.length > 0 && (
            <div className={styles.group}>
              {videos.map(v => (
                <Link key={v.path || v.id} to={`/watch/${v.id}`} className={styles.videoRow}>
                  <VideoThumb video={v} />
                  <div className={styles.videoInfo}>
                    <span className={styles.rowName}>{v.title}</span>
                    <span className={styles.videoFile}>{v.filename || v.name}</span>
                  </div>
                  <div className={styles.videoBadges}>
                    {v.duration && <span className={styles.badge}>{fmtDur(v.duration)}</span>}
                    {v.extension && (
                      <span className={`${styles.badge} ${styles.extBadge}`}>{v.extension.toUpperCase()}</span>
                    )}
                    {v.size_mb != null && (
                      <span className={`${styles.badge} ${styles.sizeBadge}`}>{fmtSize(v.size_mb)}</span>
                    )}
                    {profile && (
                      <button
                        className={`${styles.wlRowBtn} ${wlIds.has(v.id) ? styles.wlRowBtnActive : ''}`}
                        onClick={e => { e.preventDefault(); e.stopPropagation(); wlToggle(v.id) }}
                        title={wlIds.has(v.id) ? 'Remove from Watchlist' : 'Add to Watchlist'}
                      >
                        <BookmarkSvg filled={wlIds.has(v.id)} />
                      </button>
                    )}
                  </div>
                  <PlayArrow />
                </Link>
              ))}
            </div>
          )}
        </div>
      )}
    </main>
  )
}

// ── Breadcrumb ─────────────────────────────────────────────────────────────

function Breadcrumb({ path, libraryRoot, onNavigate }) {
  const parts = path.split('/').filter(Boolean)
  const segments = parts.map((seg, i) => ({
    label: seg,
    fullPath: '/' + parts.slice(0, i + 1).join('/'),
  }))
  const last = segments.length - 1

  const isNavigable = (fullPath) => {
    if (!libraryRoot) return true
    return fullPath === libraryRoot || fullPath.startsWith(libraryRoot + '/')
  }

  return (
    <nav className={styles.breadcrumb} aria-label="Path">
      {segments.map((seg, i) => (
        <span key={seg.fullPath} className={styles.bcSegment}>
          {i > 0 && <span className={styles.bcSep}>/</span>}
          {i < last && isNavigable(seg.fullPath) ? (
            <button className={styles.bcLink} onClick={() => onNavigate(seg.fullPath)}>
              {seg.label}
            </button>
          ) : (
            <span className={i === last ? styles.bcCurrent : styles.bcDim}>{seg.label}</span>
          )}
        </span>
      ))}
    </nav>
  )
}

// ── Sub-components ─────────────────────────────────────────────────────────

function VideoThumb({ video }) {
  const [failed, setFailed] = useState(false)
  const hue = video?.id ? parseInt(video.id.slice(0, 4), 16) % 360 : 200

  if (!video?.id || failed) {
    return (
      <div
        className={styles.thumbPlaceholder}
        style={{ background: `linear-gradient(135deg,hsl(${hue},40%,18%),hsl(${(hue+40)%360},40%,10%))` }}
      >
        <span>▶</span>
      </div>
    )
  }
  return (
    <img
      className={styles.thumb}
      src={api.thumbnailUrl(video.id)}
      alt={video.title}
      loading="lazy"
      onError={() => setFailed(true)}
    />
  )
}

function FolderIcon({ name }) {
  const hue = (name || '').split('').reduce((a, c) => a + c.charCodeAt(0), 0) % 360
  const color = `hsl(${hue},55%,52%)`
  const shadow = `hsl(${hue},55%,36%)`
  return (
    <div className={styles.folderIcon}>
      <svg width="28" height="26" viewBox="0 0 28 26" fill="none">
        <path
          d="M2 5a2 2 0 0 1 2-2h6l2.5 3H24a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5z"
          fill={color} stroke={shadow} strokeWidth="1"
        />
        <path d="M2 8h24" stroke={shadow} strokeWidth="1" opacity="0.5" />
      </svg>
    </div>
  )
}

function Skeleton() {
  return (
    <div className={styles.skeleton}>
      {Array.from({ length: 6 }).map((_, i) => (
        <div key={i} className={styles.skeletonRow} style={{ animationDelay: `${i * 60}ms` }} />
      ))}
    </div>
  )
}

// ── Icons ──────────────────────────────────────────────────────────────────

function BackIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
      <polyline points="15 18 9 12 15 6"/>
    </svg>
  )
}
function ChevronIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <polyline points="9 18 15 12 9 6"/>
    </svg>
  )
}
function PlayArrow() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={styles.playArrow}>
      <polyline points="9 18 15 12 9 6"/>
    </svg>
  )
}
function PlayAllIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor">
      <polygon points="5 3 19 12 5 21 5 3"/>
    </svg>
  )
}
function PlaylistIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
      <rect x="2" y="4" width="9" height="9" rx="1"/>
      <rect x="2" y="15" width="9" height="5" rx="1" opacity="0.5"/>
      <line x1="14" y1="6" x2="22" y2="6"/>
      <line x1="14" y1="10" x2="22" y2="10"/>
      <line x1="14" y1="16" x2="22" y2="16"/>
      <line x1="14" y1="20" x2="22" y2="20"/>
    </svg>
  )
}
function FolderCountIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>
    </svg>
  )
}
function VideoCountIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <polygon points="23 7 16 12 23 17 23 7"/>
      <rect x="1" y="5" width="15" height="14" rx="2"/>
    </svg>
  )
}
function PlaylistCountIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <line x1="8" y1="6" x2="21" y2="6"/>
      <line x1="8" y1="12" x2="21" y2="12"/>
      <line x1="8" y1="18" x2="21" y2="18"/>
      <polyline points="3 6 4 7 6 5"/>
      <polyline points="3 12 4 13 6 11"/>
      <polyline points="3 18 4 19 6 17"/>
    </svg>
  )
}
function BookmarkSvg({ filled }) {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24"
      fill={filled ? 'currentColor' : 'none'}
      stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
      <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>
    </svg>
  )
}

function FolderWlBtn({ path, addAll }) {
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)

  const handle = async (e) => {
    e.stopPropagation()
    if (busy) return
    setBusy(true)
    try {
      const res = await api.browseLibrary(path)
      const ids = []
      for (const entry of res.entries || []) {
        if (entry.type === 'video') ids.push(entry.id)
        if (entry.type === 'playlist') (entry.videos || []).forEach(v => ids.push(v.id))
      }
      if (ids.length > 0) {
        addAll(ids)
        setSaved(true)
        setTimeout(() => setSaved(false), 2500)
      }
    } catch {}
    setBusy(false)
  }

  return (
    <button
      className={`${styles.wlRowBtn} ${saved ? styles.wlRowBtnActive : ''}`}
      onClick={handle}
      title="Add folder to Watchlist"
    >
      <BookmarkSvg filled={saved} />
      <span>{busy ? '…' : saved ? 'Saved' : 'Save all'}</span>
    </button>
  )
}

