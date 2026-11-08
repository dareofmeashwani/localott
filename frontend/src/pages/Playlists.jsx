import { useEffect, useState } from 'react'
import { api } from '../api'
import PlaylistCard from '../components/PlaylistCard'
import styles from './Playlists.module.css'

export default function Playlists() {
  const [playlists, setPlaylists] = useState([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.getPlaylists()
      .then(res => setPlaylists(res.playlists || []))
      .catch(console.error)
      .finally(() => setLoading(false))
  }, [])

  return (
    <main className={`page ${styles.page}`}>
      <div className={styles.header}>
        <div className={styles.headerLeft}>
          <div className={styles.iconWrap}><PlaylistIcon size={22} /></div>
          <div>
            <h1 className={styles.heading}>Playlists</h1>
            {!loading && playlists.length > 0 && (
              <p className={styles.sub}>{playlists.length} playlist{playlists.length !== 1 ? 's' : ''} detected</p>
            )}
          </div>
        </div>
        {!loading && playlists.length > 0 && (
          <span className={styles.countBadge}>{playlists.length}</span>
        )}
      </div>

      {loading ? (
        <div className={styles.grid}>
          {Array.from({ length: 8 }).map((_, i) => (
            <div key={i} className={styles.skeletonCard} style={{ animationDelay: `${i * 60}ms` }} />
          ))}
        </div>
      ) : playlists.length === 0 ? (
        <div className={styles.empty}>
          <div className={styles.emptyIcon}><PlaylistIcon size={48} /></div>
          <h2 className={styles.emptyTitle}>No playlists detected</h2>
          <p className={styles.emptySub}>
            Playlists are auto-detected when a folder contains videos with similar names
            (e.g. episodes, parts, or numbered files).
          </p>
        </div>
      ) : (
        <div className={styles.grid}>
          {playlists.map(pl => (
            <PlaylistCard key={pl.id} playlist={pl} />
          ))}
        </div>
      )}
    </main>
  )
}

function PlaylistIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <rect x="2" y="4" width="9" height="9" rx="1"/>
      <rect x="2" y="15" width="9" height="5" rx="1" opacity="0.5"/>
      <line x1="14" y1="6" x2="22" y2="6"/>
      <line x1="14" y1="10" x2="22" y2="10"/>
      <line x1="14" y1="16" x2="22" y2="16"/>
      <line x1="14" y1="20" x2="22" y2="20"/>
    </svg>
  )
}
