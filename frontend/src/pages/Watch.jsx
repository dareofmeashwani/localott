import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { MediaPlayer, MediaProvider, Track } from '@vidstack/react'
import { defaultLayoutIcons, DefaultVideoLayout, DefaultMenuSection, DefaultMenuRadioGroup } from '@vidstack/react/player/layouts/default'
import Hls from 'hls.js'
import '@vidstack/react/player/styles/default/theme.css'
import '@vidstack/react/player/styles/default/layouts/video.css'
import { api } from '../api'
import VideoCard from '../components/VideoCard'
import { useProfile } from '../context/ProfileContext'
import { useWatchlist } from '../context/WatchlistContext'
import styles from './Watch.module.css'

// "Are you still watching?" gate — only for long videos, Netflix-style.
const LONG_VIDEO_MIN_SECONDS = 60 * 60       // feature applies only above 60 min
const STILL_WATCHING_IDLE_SECONDS = 30 * 60  // prompt after this much no-interaction playback
const STILL_WATCHING_COUNTDOWN = 30          // seconds to confirm before auto-pausing

function fmtDur(s) {
  if (!s) return null
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = Math.floor(s % 60)
  return h > 0 ? `${h}:${String(m).padStart(2,'0')}:${String(sec).padStart(2,'0')}` : `${m}:${String(sec).padStart(2,'0')}`
}
function fmtSize(mb) { return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB` }

function validDuration(el) {
  return el && !isNaN(el.duration) && isFinite(el.duration) && el.duration > 0
}

function trackLabel(t, fallback) {
  const parts = []
  if (t.language) parts.push(t.language.toUpperCase())
  if (t.title) parts.push(t.title)
  if (t.channels) parts.push(`${t.channels}ch`)
  return parts.length ? parts.join(' · ') : fallback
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
  const videoRef = useRef(null)          // underlying <video> element (from provider)
  const playerRef = useRef(null)         // Vidstack MediaPlayer instance
  const [media, setMedia] = useState(null) // element in state → drives listener effects
  const lastSaveRef = useRef(0)

  // Playback decision (direct vs HLS transcode) + track/subtitle lists
  const [info, setInfo] = useState(null)
  const [audioIdx, setAudioIdx] = useState(0)
  const [burnIdx, setBurnIdx] = useState(null)
  const [qHeight, setQHeight] = useState(null)   // null = original quality
  const [tracksOpen, setTracksOpen] = useState(false)
  const pendingSeekRef = useRef(null)

  // Auto-advance: countdown to next video after current ends
  const [nextCountdown, setNextCountdown] = useState(null)
  const nextTimerRef = useRef(null)

  // "Are you still watching?" gate (long videos only)
  const [stillWatching, setStillWatching] = useState(null)  // null | 'prompt' | 'paused'
  const [swCountdown, setSwCountdown] = useState(null)
  const swStateRef = useRef(null)
  const lastActivityRef = useRef(Date.now())
  const swTimerRef = useRef(null)
  useEffect(() => { swStateRef.current = stillWatching }, [stillWatching])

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
    const wasFullscreen = !!(document.fullscreenElement || document.webkitFullscreenElement)
    navigate(`/watch/${cur.videos[index].id}`, {
      state: { playlist: { ...cur, currentIndex: index }, startFullscreen: wasFullscreen },
    })
  }, [navigate])

  // Load video metadata
  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setResumePos(null)
    setCountdown(null)
    setNextCountdown(null)
    clearTimeout(nextTimerRef.current)
    setDurationReady(false)
    setStillWatching(null)
    setSwCountdown(null)
    lastActivityRef.current = Date.now()
    api.getVideo(id)
      .then(d => { if (!cancelled) setData(d) })
      .catch(console.error)
      .finally(() => { if (!cancelled) setLoading(false) })
    // Scroll the active playlist item into view
    setTimeout(() => {
      trayRef.current?.querySelector('[data-active="true"]')
        ?.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' })
    }, 200)
    return () => { cancelled = true }
  }, [id])

  // Decide direct-play vs transcode and load track/subtitle lists
  useEffect(() => {
    let cancelled = false
    setInfo(null)
    setAudioIdx(0)
    setBurnIdx(null)
    setQHeight(null)
    setTracksOpen(false)
    api.getStreamInfo(id).then(i => {
      if (cancelled) return
      setInfo(i)
      if (i.mode === 'hls' && i.default_variant) {
        const m = /^a(\d+)-s(none|burn\d+)$/.exec(i.default_variant)
        if (m) {
          setAudioIdx(Number(m[1]))
          setBurnIdx(m[2] === 'none' ? null : Number(m[2].slice(4)))
        }
      }
    }).catch(console.error)
    return () => { cancelled = true }
  }, [id])

  // Load progress & watchlist once video is ready
  useEffect(() => {
    if (!profile || !data) return
    let cancelled = false
    api.getVideoStatus(id).then(res => {
      if (cancelled) return
      const p = res.progress
      if (p && p.position > 5 && !p.completed) {
        setResumePos(p.position)
        setCountdown(5)
      }
    }).catch(console.error)
    return () => { cancelled = true }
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

  // Current HLS variant (audio + optional quality scale + optional burned subtitle)
  const variant = info?.mode === 'hls'
    ? `a${audioIdx}${qHeight != null ? '-q' + qHeight : ''}-s${burnIdx == null ? 'none' : 'burn' + burnIdx}`
    : null

  // Media source for the player: raw file (direct) or HLS playlist (transcode)
  const src = useMemo(() => {
    if (!info) return undefined
    if (info.mode === 'direct') {
      return { src: api.streamUrl(id), type: info.ext === 'webm' ? 'video/webm' : 'video/mp4' }
    }
    return { src: api.hlsUrl(id, variant), type: 'application/x-mpegurl' }
  }, [info, id, variant])

  const textSubs = info?.subtitles?.filter(s => s.type === 'text') ?? []
  const imageSubs = info?.subtitles?.filter(s => s.burn_only) ?? []
  const qualities = info?.qualities ?? []
  const hasTrackMenu = info?.mode === 'hls' && (
    (info.audio?.length ?? 0) > 1 || imageSubs.length > 0
  )

  // Capture the underlying <video> element and inject the local hls.js build
  const onProviderChange = useCallback((provider) => {
    if (!provider) return
    if (provider.type === 'hls') {
      provider.library = Hls   // offline: use the bundled build, no CDN fetch
      // On-demand transcoding means a freshly-seeked segment may take a second
      // or two to produce, and independently-encoded segments can leave tiny
      // joins. Make hls.js patient and tolerant so seeking doesn't stall.
      provider.config = {
        lowLatencyMode: false,          // VOD, not live — LL mode disrupts buffer management
        maxBufferLength: 20,            // buffer 20s ahead — matches backend prefetch (5 segs × 4s), guarantees ≥5s minimum ahead of playback
        startFragPrefetch: true,        // fetch next segment before play() is called
        maxBufferHole: 1,               // jump gaps up to 1s at segment joins
        maxFragLookUpTolerance: 0.5,
        fragLoadingTimeOut: 60000,      // allow slow cold transcodes on seek
        fragLoadingMaxRetry: 8,
        fragLoadingRetryDelay: 500,
        nudgeMaxRetry: 15,              // nudge harder past a stall before giving up
        nudgeOffset: 0.2,
        highBufferWatchdogPeriod: 1,
        appendErrorMaxRetry: 10,
      }
    }
    const el = provider.video ?? null
    videoRef.current = el
    setMedia(el)
  }, [])

  // Re-enter fullscreen when auto-advancing from a fullscreen session.
  // We listen on the 'play' event (fired by autoPlay) rather than
  // 'loadedmetadata': browsers allow requestFullscreen() from an active-
  // playback context, whereas loadedmetadata fires before play and is
  // outside any recognised gesture/media context on most desktop engines.
  const startFullscreen = location.state?.startFullscreen ?? false
  useEffect(() => {
    if (!startFullscreen || !media) return
    let claimed = false
    const tryEnter = () => {
      if (claimed) return
      claimed = true
      // Prefer the player container so Vidstack's controls are inside FS
      const container = playerRef.current ?? videoRef.current
      ;(container?.requestFullscreen ?? container?.webkitRequestFullscreen)
        ?.call(container)
        ?.catch?.(() => {
          // Container failed — fall back to raw <video>
          const el = videoRef.current
          ;(el?.requestFullscreen ?? el?.webkitRequestFullscreen)?.call(el)?.catch?.(() => {})
        })
    }
    if (!media.paused) {
      // Already playing (fast mount or cached stream)
      tryEnter()
    } else {
      media.addEventListener('play', tryEnter, { once: true })
      return () => media.removeEventListener('play', tryEnter)
    }
  }, [startFullscreen, media])

  // Force an unbroken height chain AND defeat Tizen's hardware-overlay
  // occlusion. Samsung TV paints <video> on a hardware plane below the web
  // layer and punches a transparent hole to show it; a clipped/composited
  // ancestor (Vidstack rounds corners with border-radius + overflow:hidden)
  // blocks the punch-through → correctly-sized BLACK box with audio only,
  // while fullscreen (no clip) works. CSS modules can't reach Vidstack's
  // internal elements, so set inline styles (highest specificity) on the
  // video and every ancestor up to the player root.
  useEffect(() => {
    if (!media) return
    let el = media
    for (let i = 0; i < 8 && el; i++) {
      el.style.width = '100%'
      el.style.height = '100%'
      el.style.maxHeight = '100%'
      el.style.display = 'block'
      el.style.borderRadius = '0'       // no rounded-corner clip layer
      el.style.overflow = 'visible'     // don't clip the video region
      el.style.transform = 'none'       // no compositing layer over the plane
      el.style.filter = 'none'
      el.style.willChange = 'auto'
      if (el.classList?.contains(styles.player)) break
      el = el.parentElement
    }
    media.style.objectFit = 'contain'
    media.style.backgroundColor = 'transparent'  // don't occlude the HW plane
    // Promote the <video> to its own overlay layer (Tizen punch-through)
    media.style.transform = 'translateZ(0)'
    media.style.webkitTransform = 'translateZ(0)'
  }, [media])

  // Track when the browser has loaded enough metadata to know duration
  useEffect(() => {
    if (!media) return
    const onMeta = () => setDurationReady(validDuration(media))
    media.addEventListener('loadedmetadata', onMeta)
    if (validDuration(media)) setDurationReady(true)
    return () => media.removeEventListener('loadedmetadata', onMeta)
  }, [media])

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
    if (!media || !data || !profile) return
    media.addEventListener('timeupdate', saveProgress)
    media.addEventListener('pause', saveNow)
    media.addEventListener('ended', saveNow)
    return () => {
      media.removeEventListener('timeupdate', saveProgress)
      media.removeEventListener('pause', saveNow)
      media.removeEventListener('ended', saveNow)
    }
  }, [media, data, profile, saveProgress, saveNow])

  // Save progress when navigating away (unmount)
  useEffect(() => {
    return () => {
      const { id: vid, profile: prof } = saveCtxRef.current
      doSave(videoRef.current, vid, prof)
    }
  }, [doSave])

  // Auto-advance: fire countdown when video ends and playlist has a next video
  useEffect(() => {
    if (!media) return
    const onEnded = () => {
      const cur = plRef.current
      if (!cur || cur.currentIndex >= cur.videos.length - 1) return
      setNextCountdown(3)
    }
    media.addEventListener('ended', onEnded)
    return () => media.removeEventListener('ended', onEnded)
  }, [media])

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

  // "Are you still watching?" — only for videos longer than 60 minutes
  const isLong = (data?.video?.duration ?? info?.duration ?? 0) > LONG_VIDEO_MIN_SECONDS

  // Track user interaction; prompt after a long idle stretch during playback
  useEffect(() => {
    if (!isLong) return
    const bump = () => { lastActivityRef.current = Date.now() }
    const events = ['pointerdown', 'pointermove', 'keydown', 'touchstart', 'wheel']
    events.forEach(e => window.addEventListener(e, bump, { passive: true }))
    const iv = setInterval(() => {
      const el = videoRef.current
      if (!el || el.paused || swStateRef.current !== null) return
      if (Date.now() - lastActivityRef.current >= STILL_WATCHING_IDLE_SECONDS * 1000) {
        setStillWatching('prompt')
        setSwCountdown(STILL_WATCHING_COUNTDOWN)
      }
    }, 5000)
    return () => {
      events.forEach(e => window.removeEventListener(e, bump))
      clearInterval(iv)
    }
  }, [isLong])

  // While the prompt shows the video keeps playing; pause if it isn't confirmed
  useEffect(() => {
    if (stillWatching !== 'prompt' || swCountdown === null) return
    if (swCountdown === 0) {
      videoRef.current?.pause()
      setStillWatching('paused')
      setSwCountdown(null)
      return
    }
    swTimerRef.current = setTimeout(() => setSwCountdown(c => c - 1), 1000)
    return () => clearTimeout(swTimerRef.current)
  }, [stillWatching, swCountdown])

  const confirmStillWatching = () => {
    clearTimeout(swTimerRef.current)
    lastActivityRef.current = Date.now()
    const wasPaused = stillWatching === 'paused'
    setStillWatching(null)
    setSwCountdown(null)
    if (wasPaused) videoRef.current?.play()
  }

  // Restore playback position after an audio/subtitle variant switch reloads the source
  useEffect(() => {
    const el = videoRef.current
    if (!el || pendingSeekRef.current == null) return
    const t = pendingSeekRef.current
    pendingSeekRef.current = null
    const onLoaded = () => {
      try { el.currentTime = t; el.play() } catch { /* ignore */ }
      el.removeEventListener('loadeddata', onLoaded)
    }
    el.addEventListener('loadeddata', onLoaded)
    return () => el.removeEventListener('loadeddata', onLoaded)
  }, [variant])

  const switchVariant = (nextAudio, nextBurn, nextQuality = qHeight) => {
    const el = videoRef.current
    pendingSeekRef.current = el ? el.currentTime : null
    setAudioIdx(nextAudio)
    setBurnIdx(nextBurn)
    setQHeight(nextQuality)
    setTracksOpen(false)
  }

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
        <div className={styles.playerSizer}>
        {src ? (
          <MediaPlayer
            ref={playerRef}
            key={video.id}
            className={styles.player}
            src={src}
            title={video.title}
            poster={api.thumbnailUrl(video.id)}
            autoPlay={!resumePos}
            playsInline
            googleCast={{
              receiverApplicationId: 'CC1AD845',
              metadata: {
                title:    video.title,
                subtitle: video.filename || video.name || '',
                images:   [{ url: api.thumbnailUrl(video.id) }],
              },
            }}
            onProviderChange={onProviderChange}
          >
            <MediaProvider>
              {textSubs.map(s => (
                <Track
                  key={s.index}
                  src={s.vtt_url ? api.vttUrl(s.vtt_url) : api.subUrl(id, s.index)}
                  kind="subtitles"
                  label={trackLabel(s, `Subtitle ${s.index + 1}`)}
                  lang={s.language || undefined}
                />
              ))}
            </MediaProvider>
            <DefaultVideoLayout
              icons={defaultLayoutIcons}
              slots={qualities.length > 1 ? {
                settingsMenuItemsEnd: (
                  <DefaultMenuSection label="Quality">
                    <DefaultMenuRadioGroup
                      value={qHeight != null ? String(qHeight) : 'orig'}
                      options={qualities.map(q => ({
                        label: q.label,
                        value: q.height != null ? String(q.height) : 'orig',
                      }))}
                      onChange={v => switchVariant(audioIdx, burnIdx, v === 'orig' ? null : Number(v))}
                    />
                  </DefaultMenuSection>
                ),
              } : undefined}
            />
          </MediaPlayer>
        ) : (
          <div className={styles.playerLoading} />
        )}

        {/* Audio track + burned-subtitle menu (transcoded files only) */}
        {hasTrackMenu && (
          <div className={styles.trackMenu}>
            <button
              className={styles.trackBtn}
              onClick={() => setTracksOpen(o => !o)}
              title="Audio & subtitle tracks"
            >⚙ Tracks</button>
            {tracksOpen && (
              <div className={styles.trackPanel}>
                {(info.audio?.length ?? 0) > 1 && (
                  <>
                    <div className={styles.trackGroup}>Audio</div>
                    {info.audio.map(a => (
                      <button
                        key={a.index}
                        className={`${styles.trackItem} ${a.index === audioIdx ? styles.trackActive : ''}`}
                        onClick={() => switchVariant(a.index, burnIdx)}
                      >{trackLabel(a, `Track ${a.index + 1}`)}</button>
                    ))}
                  </>
                )}
                {imageSubs.length > 0 && (
                  <>
                    <div className={styles.trackGroup}>Subtitles (burned-in)</div>
                    <button
                      className={`${styles.trackItem} ${burnIdx == null ? styles.trackActive : ''}`}
                      onClick={() => switchVariant(audioIdx, null)}
                    >Off</button>
                    {imageSubs.map(s => (
                      <button
                        key={s.index}
                        className={`${styles.trackItem} ${s.index === burnIdx ? styles.trackActive : ''}`}
                        onClick={() => switchVariant(audioIdx, s.index)}
                      >{trackLabel(s, `Subtitle ${s.index + 1}`)}</button>
                    ))}
                  </>
                )}
              </div>
            )}
          </div>
        )}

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

        {stillWatching && (
          <div className={styles.swOverlay}>
            <div className={styles.resumeBox}>
              <div className={styles.resumeIcon}>👀</div>
              <p className={styles.resumeText}>
                {stillWatching === 'paused'
                  ? <>Paused — we didn't detect any activity.<br/>Ready to keep watching?</>
                  : <>Are you still watching?</>}
              </p>
              <div className={styles.resumeActions}>
                <button className={styles.resumeBtn} onClick={confirmStillWatching}>
                  {stillWatching === 'paused' ? 'Resume' : "I'm still watching"}
                </button>
              </div>
              {stillWatching === 'prompt' && swCountdown !== null && (
                <div className={styles.countdownBar}>
                  <div
                    className={styles.countdownFill}
                    style={{ width: `${(swCountdown / STILL_WATCHING_COUNTDOWN) * 100}%` }}
                  />
                  <span className={styles.countdownLabel}>Pausing in {swCountdown}s</span>
                </div>
              )}
            </div>
          </div>
        )}
        </div>{/* playerSizer */}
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
            <CopyPathButton path={video.path} />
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

function CopyPathButton({ path }) {
  const [copied, setCopied] = useState(false)
  const copy = () => {
    navigator.clipboard?.writeText(path).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    })
  }
  return (
    <button
      className={styles.copyPathBtn}
      onClick={copy}
      title={copied ? 'Copied!' : 'Copy path'}
    >
      {copied ? <CheckIcon /> : <CopyIcon />}
    </button>
  )
}

function CopyIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>
    </svg>
  )
}

function CheckIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#4ade80" strokeWidth="2.5" strokeLinecap="round">
      <polyline points="20 6 9 17 4 12"/>
    </svg>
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
