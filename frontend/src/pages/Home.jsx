import { useEffect, useState, useCallback, useRef } from 'react'
import { api } from '../api'
import HeroBanner from '../components/HeroBanner'
import VideoRow from '../components/VideoRow'
import VideoCard from '../components/VideoCard'
import { SkeletonRow } from '../components/Skeleton'
import { useProfile } from '../context/ProfileContext'
import styles from './Home.module.css'

export default function Home({ scanning, scanCount = 0 }) {
  const { profile } = useProfile()
  const [featured, setFeatured] = useState([])
  const [allVideos, setAllVideos] = useState([])
  const [continueWatching, setContinueWatching] = useState([])
  const [progressMap, setProgressMap] = useState({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const prevScanningRef = useRef(false)

  const loadVideos = useCallback(async () => {
    try {
      const [featRes, videosRes] = await Promise.all([
        api.getFeatured(),
        api.getVideos({ limit: 500 }),
      ])
      setFeatured(featRes.videos || [])
      setAllVideos(videosRes.videos || [])
      setError(null)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [])

  // Initial load
  useEffect(() => { loadVideos() }, [loadVideos])

  // Auto-refresh when a scan completes (scanning: true → false)
  useEffect(() => {
    if (prevScanningRef.current === true && scanning === false) {
      setLoading(true)
      loadVideos()
    }
    prevScanningRef.current = scanning
  }, [scanning, loadVideos])

  const handleRemoveCW = useCallback(async (videoId) => {
    setContinueWatching(prev => prev.filter(v => v.id !== videoId))
    try { await api.dismissFromCW(videoId) } catch {}
  }, [])

  useEffect(() => {
    if (!profile) {
      setContinueWatching([])
      setProgressMap({})
      return
    }
    Promise.all([
      api.getContinueWatching(),
      api.getAllProgress(),
    ])
      .then(([cwRes, progRes]) => {
        setContinueWatching(cwRes.items || [])
        setProgressMap(progRes.progress || {})
      })
      .catch(console.error)
  }, [profile])

  if (loading) return (
    <main className="page">
      <div className={styles.heroSkeleton} />
      <SkeletonRow />
      <SkeletonRow />
    </main>
  )

  if (error) return (
    <div className={styles.state}>
      <div className={styles.stateIcon}>⚡</div>
      <h2>Cannot reach backend</h2>
      <p>Make sure the Python server is running on port 8000.</p>
      <code className={styles.hint}>make backend</code>
    </div>
  )

  if (!allVideos.length) return (
    <div className={styles.state}>
      {scanning ? (
        <>
          <div className={styles.scanSpinner} />
          <h2>Scanning library…</h2>
          {scanCount > 0 && (
            <p className={styles.scanCount}>{scanCount.toLocaleString()} videos found so far</p>
          )}
          <p>The page will update automatically when scanning is complete.</p>
        </>
      ) : (
        <>
          <div className={styles.stateIcon}>📂</div>
          <h2>No videos found</h2>
          <p>Add library paths in <strong>Settings → Manage Library Paths</strong> and trigger a Rescan.</p>
        </>
      )}
    </div>
  )

  return (
    <main className="page">
      {featured[0] && <HeroBanner video={featured[0]} />}

      {continueWatching.length > 0 && (
        <VideoRow
          title="Continue Watching"
          videos={continueWatching}
          getProgress={v => v.progress}
          onRemove={handleRemoveCW}
        />
      )}

      <section className={styles.allSection}>
        <h2 className={styles.sectionTitle}>
          All Videos
          <span className={styles.count}>{allVideos.length}</span>
          {scanning && <span className={styles.scanBadge}>scanning…</span>}
        </h2>
        <div className={styles.grid}>
          {allVideos.map((video, i) => (
            <div key={video.id} className={styles.gridItem} style={{ '--i': Math.min(i, 24) }}>
              <VideoCard
                video={video}
                progress={progressMap[video.id] ?? null}
              />
            </div>
          ))}
        </div>
      </section>
    </main>
  )
}
