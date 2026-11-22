import { useRef } from 'react'
import VideoCard from './VideoCard'
import styles from './VideoRow.module.css'

function ChevronLeft() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="15 18 9 12 15 6"/>
    </svg>
  )
}
function ChevronRight() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="9 18 15 12 9 6"/>
    </svg>
  )
}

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
            <button className={styles.arrow} onClick={() => scroll(-1)} aria-label="Scroll left"><ChevronLeft /></button>
            <button className={styles.arrow} onClick={() => scroll(1)} aria-label="Scroll right"><ChevronRight /></button>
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
