import styles from './Skeleton.module.css'

export function SkeletonCard() {
  return (
    <div className={styles.card}>
      <div className={styles.thumb} />
      <div className={styles.info}>
        <div className={styles.line} style={{ width: '75%' }} />
        <div className={styles.line} style={{ width: '45%', height: '10px', marginTop: '8px' }} />
      </div>
    </div>
  )
}

export function SkeletonRow() {
  return (
    <div className={styles.row}>
      <div className={styles.rowTitle} />
      <div className={styles.rowItems}>
        {Array.from({ length: 6 }).map((_, i) => <SkeletonCard key={i} />)}
      </div>
    </div>
  )
}
