import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import VideoCard from '../components/VideoCard'
import PlaylistCard from '../components/PlaylistCard'
import { useProfile } from '../context/ProfileContext'
import styles from './Watchlist.module.css'

function groupWatchlistItems(videos, allPlaylists) {
  const videoIdSet = new Set(videos.map(v => v.id))
  const idToPlaylist = new Map()
  for (const pl of allPlaylists) {
    for (const v of pl.videos) idToPlaylist.set(v.id, pl)
  }

  const result = []
  const usedPlaylists = new Set()
  const usedVideos = new Set()

  for (const v of videos) {
    if (usedVideos.has(v.id)) continue
    const pl = idToPlaylist.get(v.id)
    if (pl && !usedPlaylists.has(pl.id)) {
      const saved = pl.videos.filter(pv => videoIdSet.has(pv.id))
      if (saved.length >= 2) {
        result.push({ type: 'playlist', ...pl, videos: saved, video_count: saved.length })
        usedPlaylists.add(pl.id)
        saved.forEach(pv => usedVideos.add(pv.id))
        continue
      }
    }
    result.push({ type: 'video', ...v })
    usedVideos.add(v.id)
  }
  return result
}

export default function Watchlist() {
  const { profile } = useProfile()
  const [videos, setVideos] = useState([])
  const [allPlaylists, setAllPlaylists] = useState([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (!profile) return
    setLoading(true)
    Promise.all([api.getWatchlist(), api.getPlaylists()])
      .then(([wlRes, plRes]) => {
        setVideos(wlRes.videos || [])
        setAllPlaylists(plRes.playlists || [])
      })
      .catch(console.error)
      .finally(() => setLoading(false))
  }, [profile])

  if (!profile) {
    return (
      <div className={`page ${styles.state}`}>
        <BookmarkIcon size={40} />
        <p>Select a profile to see your Watchlist.</p>
      </div>
    )
  }

  const items = groupWatchlistItems(videos, allPlaylists)
  const totalLabel = videos.length === 1 ? '1 video' : `${videos.length} videos`

  return (
    <main className={`page ${styles.page}`}>
      <div className={styles.header}>
        <div className={styles.headerLeft}>
          <div className={styles.iconWrap}><BookmarkIcon size={22} /></div>
          <div>
            <h1 className={styles.heading}>Watchlist</h1>
            <p className={styles.sub}>{profile.name}</p>
          </div>
        </div>
        {!loading && videos.length > 0 && (
          <span className={styles.countBadge}>{totalLabel}</span>
        )}
      </div>

      {loading ? (
        <div className={styles.grid}>
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className={styles.skeletonCard} />
          ))}
        </div>
      ) : videos.length === 0 ? (
        <div className={styles.empty}>
          <div className={styles.emptyIcon}><BookmarkIcon size={48} /></div>
          <h2 className={styles.emptyTitle}>Nothing saved yet</h2>
          <p className={styles.emptySub}>
            While watching a video, click the <strong>+ Watchlist</strong> button to save it here.
          </p>
          <Link to="/" className={styles.browseBtn}>Browse videos</Link>
        </div>
      ) : (
        <div className={styles.grid}>
          {items.map(item =>
            item.type === 'playlist' ? (
              <PlaylistCard key={item.id} playlist={item} />
            ) : (
              <VideoCard key={item.id} video={item} />
            )
          )}
        </div>
      )}
    </main>
  )
}

function BookmarkIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24"
      fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>
    </svg>
  )
}
