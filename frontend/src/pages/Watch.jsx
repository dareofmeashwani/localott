import { useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import VideoCard from '../components/VideoCard'
import { useProfile } from '../context/ProfileContext'
import { useWatchlist } from '../context/WatchlistContext'
import styles from './Watch.module.css'

function fmtDur(s) {
  if (!s) return null
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = Math.floor(s % 60)
  return h > 0 ? `${h}:${String(m).padStart(2,'0')}:${String(sec).padStart(2,'0')}` : `${m}:${String(sec).padStart(2,'0')}`
}
function fmtSize(mb) { return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB` }

function validDuration(el) {
  return el && !isNaN(el.duration) && isFinite(el.duration) && el.duration > 0
}

export default function Watch() {
  const { id } = useParams()
  const { profile } = useProfile()
  const location = useLocation()
  const navigate = useNavigate()

  // Playlist state — passed via location.state when navigating from Browse
  const pl = location.state?.playlist ?? null
  const plRef = useRef(pl)
  useEffect(() => { plRef.current = location.state?.playlist ?? null }, [location.state])

  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [resumePos, setResumePos] = useState(null)
  const [countdown, setCountdown] = useState(null)
  const countdownRef = useRef(null)
  const { ids: wlIds, toggle: wlToggle } = useWatchlist()
  const inWatchlist = wlIds.has(id)
  const [durationReady, setDurationReady] = useState(false)
  const videoRef = useRef(null)
  const lastSaveRef = useRef(0)

  // Auto-advance: countdown to next video after current ends
  const [nextCountdown, setNextCountdown] = useState(null)
  const nextTimerRef = useRef(null)

  // Keep a ref to latest (id, profile) for use in unmount cleanup
  const saveCtxRef = useRef({ id, profile })
  useEffect(() => { saveCtxRef.current = { id, profile } }, [id, profile])

  const trayRef = useRef(null)

  // Navigate to a video within the current playlist
  const goToPlaylistVideo = useCallback((index) => {
    const cur = plRef.current
    if (!cur || index < 0 || index >= cur.videos.length) return
    clearTimeout(nextTimerRef.current)
    setNextCountdown(null)
    navigate(`/watch/${cur.videos[index].id}`, {
      state: { playlist: { ...cur, currentIndex: index } },
    })
  }, [navigate])

  // Load video metadata
  useEffect(() => {
    setLoading(true)
    setResumePos(null)
    setCountdown(null)
    setNextCountdown(null)
    clearTimeout(nextTimerRef.current)
    setDurationReady(false)
    api.getVideo(id).then(setData).catch(console.error).finally(() => setLoading(false))
    // Scroll the active playlist item into view
    setTimeout(() => {
      trayRef.current?.querySelector('[data-active="true"]')
        ?.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' })
    }, 200)
  }, [id])

  // Load progress & watchlist once video is ready
  useEffect(() => {
    if (!profile || !data) return
    api.getVideoStatus(id).then(res => {
      const p = res.progress
      if (p && p.position > 5 && !p.completed) {
        setResumePos(p.position)
        setCountdown(5)
      }
    }).catch(console.error)
  }, [id, profile, data])

  // Countdown timer — auto-resume when it hits 0
  useEffect(() => {
    if (countdown === null) return
    if (countdown === 0) {
      handleResume(resumePos)
      return
    }
    countdownRef.current = setTimeout(() => setCountdown(c => c - 1), 1000)
    return () => clearTimeout(countdownRef.current)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [countdown])

  // Track when the browser has loaded enough metadata to know duration
  useEffect(() => {
    const el = videoRef.current
    if (!el) return
    const onMeta = () => setDurationReady(validDuration(el))
    el.addEventListener('loadedmetadata', onMeta)
    if (validDuration(el)) setDurationReady(true) // already loaded
    return () => el.removeEventListener('loadedmetadata', onMeta)
  }, [data])

  const doSave = useCallback((el, vidId, prof) => {
    if (!el || !validDuration(el) || !prof) return
    api.saveProgress(vidId, { position: el.currentTime, duration: el.duration }).catch(() => {})
  }, [])

  // Throttled save during playback (every 5s)
  const saveProgress = useCallback(() => {
    const el = videoRef.current
    if (!durationReady) return
    const now = Date.now()
    if (now - lastSaveRef.current < 5000) return
    lastSaveRef.current = now
    doSave(el, id, profile)
  }, [id, profile, durationReady, doSave])

  // Immediate save on pause / ended
  const saveNow = useCallback(() => {
    const el = videoRef.current
    if (!durationReady) return
    lastSaveRef.current = Date.now()
    doSave(el, id, profile)
  }, [id, profile, durationReady, doSave])

  // Attach playback listeners
  useEffect(() => {
    const el = videoRef.current
    if (!el || !data || !profile) return
    el.addEventListener('timeupdate', saveProgress)
    el.addEventListener('pause', saveNow)
    el.addEventListener('ended', saveNow)
    return () => {
      el.removeEventListener('timeupdate', saveProgress)
      el.removeEventListener('pause', saveNow)
      el.removeEventListener('ended', saveNow)
    }
  }, [data, profile, saveProgress, saveNow])

  // Save progress when navigating away (unmount)
  useEffect(() => {
    return () => {
      const { id: vid, profile: prof } = saveCtxRef.current
      doSave(videoRef.current, vid, prof)
    }
  }, [doSave])

  // Keyboard shortcuts
  useEffect(() => {
    const el = videoRef.current
    if (!el) return
    const handler = (e) => {
      if (e.target.tagName === 'INPUT') return
      if (e.key === ' ' || e.key === 'k') { e.preventDefault(); el.paused ? el.play() : el.pause() }
      if (e.key === 'ArrowRight') el.currentTime += 10
      if (e.key === 'ArrowLeft')  el.currentTime -= 10
      if (e.key === 'f') el.requestFullscreen?.()
      if (e.key === 'm') el.muted = !el.muted
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [data])

  // Auto-advance: fire countdown when video ends and playlist has a next video
  useEffect(() => {
    const el = videoRef.current
    if (!el) return
    const onEnded = () => {
      const cur = plRef.current
      if (!cur || cur.currentIndex >= cur.videos.length - 1) return
      setNextCountdown(3)
    }
    el.addEventListener('ended', onEnded)
    return () => el.removeEventListener('ended', onEnded)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data])

  // Tick the auto-advance countdown
  useEffect(() => {
    if (nextCountdown === null) return
    if (nextCountdown === 0) {
      goToPlaylistVideo((plRef.current?.currentIndex ?? 0) + 1)
      return
    }
    nextTimerRef.current = setTimeout(() => setNextCountdown(n => n - 1), 1000)
    return () => clearTimeout(nextTimerRef.current)
  }, [nextCountdown, goToPlaylistVideo])

  const cancelNextAdvance = () => {
    clearTimeout(nextTimerRef.current)
    setNextCountdown(null)
  }

  const handleResume = (pos) => {
    clearTimeout(countdownRef.current)
    setCountdown(null)
    setResumePos(null)
    const el = videoRef.current
    if (!el) return
    el.currentTime = pos
    el.play()
  }

  const toggleWatchlist = () => {
    if (!profile) return
    wlToggle(id)
  }

  if (loading) return (
    <div className={styles.state}>
      <div style={{ width: '48px', height: '48px', borderRadius: '50%', background: 'var(--grad)',
        animation: 'pulseGlow 1.5s ease-in-out infinite' }} />
    </div>
  )
  if (!data) return <div className={styles.state}>Video not found.</div>

  const { video, related } = data

  return (
    <main className={`page ${styles.page}`}>
      <div className={styles.playerWrap}>
        <video
          ref={videoRef}
          key={video.id}
          className={styles.player}
          src={api.streamUrl(video.id)}
          controls
          autoPlay={!resumePos}
          playsInline
        />
        {resumePos && (
          <div className={styles.resumeOverlay}>
            <div className={styles.resumeBox}>
              <div className={styles.resumeIcon}>▶</div>
              <p className={styles.resumeText}>
                Continue from <strong>{fmtDur(resumePos)}</strong>?
              </p>
              <div className={styles.resumeActions}>
                <button className={styles.resumeBtn} onClick={() => handleResume(resumePos)}>
                  Resume
                </button>
                <button className={styles.startOverBtn} onClick={() => handleResume(0)}>
                  Start over
                </button>
              </div>
              {countdown !== null && countdown > 0 && (
                <div className={styles.countdownBar}>
                  <div
                    className={styles.countdownFill}
                    style={{ width: `${(countdown / 5) * 100}%` }}
                  />
                  <span className={styles.countdownLabel}>Resuming in {countdown}s</span>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Playlist prev/next overlays */}
        {pl && pl.currentIndex > 0 && (
          <button
            className={`${styles.plNav} ${styles.plNavPrev}`}
            onClick={() => goToPlaylistVideo(pl.currentIndex - 1)}
            title="Previous video"
          >‹</button>
        )}
        {pl && pl.currentIndex < pl.videos.length - 1 && (
          <button
            className={`${styles.plNav} ${styles.plNavNext}`}
            onClick={() => goToPlaylistVideo(pl.currentIndex + 1)}
            title="Next video"
          >›</button>
        )}

        {/* Auto-advance toast */}
        {nextCountdown !== null && (
          <div className={styles.nextToast}>
            <span>Playing next in {nextCountdown}s…</span>
            <button className={styles.nextToastCancel} onClick={cancelNextAdvance}>Cancel</button>
          </div>
        )}
      </div>

      {/* Playlist tray */}
      {pl && (
        <div className={styles.playlistTray} ref={trayRef}>
          <div className={styles.trayHeader}>
            <span className={styles.trayTitle}>{pl.title}</span>
            <span className={styles.trayPos}>{pl.currentIndex + 1} / {pl.videos.length}</span>
          </div>
          <div className={styles.trayScroll}>
            {pl.videos.map((v, i) => (
              <button
                key={v.id}
                data-active={i === pl.currentIndex ? 'true' : undefined}
                className={`${styles.trayItem} ${i === pl.currentIndex ? styles.trayItemActive : ''}`}
                onClick={() => goToPlaylistVideo(i)}
                title={v.title || v.name}
              >
                <span className={styles.trayIndex}>{i + 1}</span>
                <img
                  className={styles.trayThumb}
                  src={api.thumbnailUrl(v.id)}
                  alt=""
                  loading="lazy"
                  onError={e => { e.target.style.display = 'none' }}
                />
                <span className={styles.trayName}>{v.title || v.name}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      <div className={styles.body}>
        <div>
          <span className={styles.catBadge}>{video.category}</span>
          <h1 className={styles.title}>{video.title}</h1>
          <div className={styles.meta}>
            {video.duration && <span>{fmtDur(video.duration)}</span>}
            {video.duration && <span className={styles.metaSep}>·</span>}
            <span className={styles.metaChip}>{video.extension?.toUpperCase()}</span>
            <span className={styles.metaSep}>·</span>
            <span>{fmtSize(video.size_mb)}</span>
            <span className={styles.metaSep}>·</span>
            <span className={styles.filename}>{video.filename}</span>
            {profile && (
              <>
                <span className={styles.metaSep}>·</span>
                <button
                  className={`${styles.watchlistBtn} ${inWatchlist ? styles.watchlistActive : ''}`}
                  onClick={toggleWatchlist}
                  title={inWatchlist ? 'Remove from Watchlist' : 'Add to Watchlist'}
                >
                  <BookmarkIcon filled={inWatchlist} />
                  {inWatchlist ? 'In Watchlist' : '+ Watchlist'}
                </button>
              </>
            )}
            {pl && (
              <>
                <span className={styles.metaSep}>·</span>
                <span className={styles.plPosBadge}>{pl.title} · {pl.currentIndex + 1}/{pl.videos.length}</span>
              </>
            )}
          </div>
          <div className={styles.shortcuts}>
            <kbd>Space</kbd> play/pause
            <kbd>←</kbd><kbd>→</kbd> seek 10s
            <kbd>F</kbd> fullscreen
            <kbd>M</kbd> mute
          </div>
          <div className={styles.pathRow}>
            <span className={styles.pathLabel}>Path</span>
            <span className={styles.pathValue}>{video.path}</span>
          </div>
        </div>

        {related.length > 0 && (
          <div>
            <h2 className={styles.relHeading}>More in {video.category}</h2>
            <div className={styles.relGrid}>
              {related.map(v => <VideoCard key={v.id} video={v} />)}
            </div>
          </div>
        )}
      </div>
    </main>
  )
}

function BookmarkIcon({ filled }) {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24"
      fill={filled ? 'currentColor' : 'none'}
      stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>
    </svg>
  )
}
