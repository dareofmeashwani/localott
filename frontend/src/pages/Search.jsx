import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api'
import VideoCard from '../components/VideoCard'
import styles from './Search.module.css'

export default function Search() {
  const [params] = useSearchParams()
  const query = params.get('q') || ''
  const [results, setResults] = useState([])
  const [loading, setLoading] = useState(false)
  const [searched, setSearched] = useState(false)

  useEffect(() => {
    if (!query) return
    setLoading(true)
    api.search(query)
      .then(r => { setResults(r.videos || []); setSearched(true) })
      .catch(console.error)
      .finally(() => setLoading(false))
  }, [query])

  return (
    <main className={`page ${styles.page}`}>
      <div className={styles.header}>
        <h1 className={styles.heading}>
          {query ? (
            <>Results for <span className="grad-text">"{query}"</span></>
          ) : 'Search'}
        </h1>
        {searched && !loading && (
          <span className={styles.count}>{results.length} found</span>
        )}
      </div>

      {searched && !loading && results.length === 0 && (
        <div className={styles.empty}>
          <div className={styles.emptyIcon}>🔍</div>
          <p>No videos match "{query}"</p>
        </div>
      )}

      <div className={styles.grid}>
        {results.map((v, i) => (
          <div key={v.id} className={styles.gridItem} style={{ animationDelay: `${i * 35}ms` }}>
            <VideoCard video={v} />
          </div>
        ))}
      </div>
    </main>
  )
}
