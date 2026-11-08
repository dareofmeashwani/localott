import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { useWatchlist } from '../context/WatchlistContext'
import styles from './VideoCard.module.css'

function formatSize(mb) {
  return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB`
}
function formatDuration(s) {
  if (!s) return null
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = Math.floor(s % 60)
  return h > 0
    ? `${h}:${String(m).padStart(2,'0')}:${String(sec).padStart(2,'0')}`
    : `${m}:${String(sec).padStart(2,'0')}`
}

export default function VideoCard({ video, progress }) {
  const [imgFailed, setImgFailed] = useState(false)
  const cardRef = useRef(null)
  const { ids, toggle } = useWatchlist()
  const inWL = ids.has(video.id)

  const onMouseMove = (e) => {
    const el = cardRef.current
    if (!el) return
    const { left, top, width, height } = el.getBoundingClientRect()
    const x = (e.clientX - left) / width - 0.5
    const y = (e.clientY - top) / height - 0.5
    el.style.setProperty('--rx', `${y * -12}deg`)
    el.style.setProperty('--ry', `${x * 12}deg`)
    el.style.setProperty('--gx', `${(x + 0.5) * 100}%`)
    el.style.setProperty('--gy', `${(y + 0.5) * 100}%`)
  }
  const onMouseLeave = () => {
    const el = cardRef.current
    if (!el) return
    el.style.setProperty('--rx', '0deg')
    el.style.setProperty('--ry', '0deg')
  }

  return (
    <Link
      to={`/watch/${video.id}`}
      className={styles.card}
      ref={cardRef}
      onMouseMove={onMouseMove}
      onMouseLeave={onMouseLeave}
    >
      <div className={styles.glare} />

      <div className={styles.thumb}>
        {!imgFailed ? (
          <img
            src={api.thumbnailUrl(video.id)}
            alt={video.title}
            loading="lazy"
            onError={() => setImgFailed(true)}
          />
        ) : (
          <Placeholder title={video.title} videoId={video.id} />
        )}
        <div className={styles.overlay}>
          <div className={styles.playRing}>
            <svg width="22" height="22" viewBox="0 0 24 24" fill="white">
              <polygon points="5,3 19,12 5,21" />
            </svg>
          </div>
        </div>
        <button
          className={`${styles.wlBtn} ${inWL ? styles.wlBtnActive : ''}`}
          onClick={e => { e.preventDefault(); e.stopPropagation(); toggle(video.id) }}
          title={inWL ? 'Remove from Watchlist' : 'Add to Watchlist'}
        >
          <BookmarkSvg filled={inWL} />
        </button>
        {video.duration && (
          <span className={styles.duration}>{formatDuration(video.duration)}</span>
        )}
        {progress && (
          <div className={styles.progressBar}>
            <div
              className={styles.progressFill}
              style={{ width: `${Math.min(progress.percent ?? 0, 100)}%` }}
            />
          </div>
        )}
      </div>

      <div className={styles.info}>
        <p className={styles.title}>{video.title}</p>
        <div className={styles.meta}>
          <span className={styles.cat}>{video.category}</span>
          <span className={styles.ext}>{video.extension.toUpperCase()}</span>
          <span className={styles.size}>{formatSize(video.size_mb)}</span>
        </div>
      </div>
    </Link>
  )
}

function Placeholder({ title, videoId }) {
  const hue = parseInt(videoId.slice(0, 4), 16) % 360
  return (
    <div
      className={styles.placeholder}
      style={{ background: `linear-gradient(135deg, hsl(${hue},45%,18%), hsl(${(hue+55)%360},45%,10%))` }}
    >
      <span className={styles.placeholderIcon}>▶</span>
      <span className={styles.placeholderTitle}>{title}</span>
    </div>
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
