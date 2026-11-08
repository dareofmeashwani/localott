import { useRef } from 'react'
import VideoCard from './VideoCard'
import styles from './VideoRow.module.css'

export default function VideoRow({ title, videos, getProgress, onRemove }) {
  const rowRef = useRef(null)
  const scroll = (dir) => rowRef.current?.scrollBy({ left: dir * 280, behavior: 'smooth' })

  if (!videos?.length) return null

  return (
    <section className={styles.section}>
      <div className={styles.header}>
        <h2 className={styles.title}>{title}</h2>
        <div className={styles.right}>
          <span className={styles.count}>{videos.length}</span>
          <div className={styles.arrows}>
            <button className={styles.arrow} onClick={() => scroll(-1)}>‹</button>
            <button className={styles.arrow} onClick={() => scroll(1)}>›</button>
          </div>
        </div>
      </div>
      <div className={styles.row} ref={rowRef}>
        {videos.map((v, i) => (
          <div className={styles.item} key={v.id} style={{ animationDelay: `${i * 40}ms` }}>
            <VideoCard video={v} progress={getProgress ? getProgress(v) : null} />
            {onRemove && (
              <button
                className={styles.dismissBtn}
                onClick={(e) => { e.preventDefault(); onRemove(v.id) }}
                title="Remove from Continue Watching"
              >
                ×
              </button>
            )}
          </div>
        ))}
      </div>
    </section>
  )
}
