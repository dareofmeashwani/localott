import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import styles from './HeroBanner.module.css'

export default function HeroBanner({ video }) {
  const [imgLoaded, setImgLoaded] = useState(false)
  if (!video) return null
  const hue = parseInt(video.id.slice(0, 4), 16) % 360

  return (
    <div className={styles.hero}>
      {/* Ambient color based on video id */}
      <div className={styles.ambient}
        style={{ background: `radial-gradient(ellipse 80% 60% at 20% 50%, hsl(${hue},60%,18%) 0%, transparent 70%)` }}
      />

      {/* Blurred thumbnail bg */}
      <img
        src={api.thumbnailUrl(video.id)}
        alt=""
        aria-hidden
        className={`${styles.bgImg} ${imgLoaded ? styles.bgImgLoaded : ''}`}
        onLoad={() => setImgLoaded(true)}
        onError={e => { e.target.style.display = 'none' }}
      />

      {/* Gradient overlays */}
      <div className={styles.gradLeft} />
      <div className={styles.gradBottom} />

      {/* Decorative glow orb */}
      <div className={styles.orb}
        style={{ background: `radial-gradient(circle, hsl(${hue},70%,50%) 0%, transparent 70%)` }}
      />

      <div className={styles.content}>
        <div className={styles.badge}>
          <span className={styles.badgeDot} />
          {video.category}
        </div>
        <h1 className={styles.title}>{video.title}</h1>
        <p className={styles.meta}>
          <span className={styles.metaChip}>{video.extension?.toUpperCase()}</span>
          <span className={styles.metaSep}>·</span>
          <span>{video.size_mb >= 1024 ? `${(video.size_mb / 1024).toFixed(1)} GB` : `${video.size_mb} MB`}</span>
        </p>
        <div className={styles.actions}>
          <Link to={`/watch/${video.id}`} className={styles.playBtn}>
            <PlayIcon />
            Play Now
          </Link>
          <Link to="/browse" className={styles.browseBtn}>
            Browse All
          </Link>
        </div>
      </div>
    </div>
  )
}

function PlayIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
      <polygon points="5,3 19,12 5,21" />
    </svg>
  )
}
