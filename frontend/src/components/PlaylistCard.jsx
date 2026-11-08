import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useWatchlist } from '../context/WatchlistContext'
import styles from './PlaylistCard.module.css'

export default function PlaylistCard({ playlist }) {
  const navigate = useNavigate()
  const [imgFailed, setImgFailed] = useState(false)
  const { ids, toggle, addAll } = useWatchlist()
  const first = playlist.videos[0]

  // Saved = every video in the playlist is bookmarked
  const allSaved = playlist.videos.length > 0 && playlist.videos.every(v => ids.has(v.id))

  const play = () => {
    navigate(`/watch/${first.id}`, {
      state: {
        playlist: {
          id: playlist.id,
          title: playlist.title,
          videos: playlist.videos,
          currentIndex: 0,
        },
      },
    })
  }

  const toggleSave = (e) => {
    e.stopPropagation()
    if (allSaved) {
      playlist.videos.forEach(v => toggle(v.id))
    } else {
      addAll(playlist.videos.map(v => v.id))
    }
  }

  return (
    <div className={styles.card} onClick={play} role="button" tabIndex={0}
      onKeyDown={e => e.key === 'Enter' && play()}>
      <div className={styles.thumb}>
        {!imgFailed ? (
          <img
            src={api.thumbnailUrl(first.id)}
            alt={playlist.title}
            loading="lazy"
            onError={() => setImgFailed(true)}
          />
        ) : (
          <div className={styles.placeholder}>
            <span className={styles.placeholderIcon}>▶▶</span>
          </div>
        )}
        <div className={styles.overlay}>
          <div className={styles.playRing}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="white">
              <polygon points="5,3 19,12 5,21" />
            </svg>
          </div>
        </div>
        <button
          className={`${styles.wlBtn} ${allSaved ? styles.wlBtnActive : ''}`}
          onClick={toggleSave}
          title={allSaved ? 'Remove from Watchlist' : 'Save all to Watchlist'}
        >
          <BookmarkSvg filled={allSaved} />
        </button>
        <span className={styles.countBadge}>{playlist.video_count} videos</span>
        <div className={styles.stackLines}>
          <div className={styles.stackLine} />
          <div className={styles.stackLine} />
        </div>
      </div>
      <div className={styles.info}>
        <p className={styles.title}>{playlist.title}</p>
        <p className={styles.sub}>{playlist.video_count} episodes</p>
      </div>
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
