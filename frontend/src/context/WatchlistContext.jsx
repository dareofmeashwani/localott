import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { useProfile } from './ProfileContext'

const WatchlistContext = createContext(null)

export function WatchlistProvider({ children }) {
  const { profile } = useProfile()
  const [ids, setIds] = useState(new Set())
  const idsRef = useRef(new Set())

  const setAndSync = (next) => {
    idsRef.current = next
    setIds(next)
  }

  useEffect(() => {
    if (!profile) { setAndSync(new Set()); return }
    api.getWatchlist()
      .then(res => setAndSync(new Set((res.videos || []).map(v => v.id))))
      .catch(console.error)
  }, [profile])

  const toggle = useCallback(async (videoId) => {
    const wasIn = idsRef.current.has(videoId)
    const next = new Set(idsRef.current)
    wasIn ? next.delete(videoId) : next.add(videoId)
    setAndSync(next)
    try {
      await (wasIn ? api.removeFromWatchlist(videoId) : api.addToWatchlist(videoId))
    } catch {
      const revert = new Set(idsRef.current)
      wasIn ? revert.add(videoId) : revert.delete(videoId)
      setAndSync(revert)
    }
  }, [])

  const addAll = useCallback(async (videoIds) => {
    const toAdd = videoIds.filter(id => !idsRef.current.has(id))
    if (!toAdd.length) return
    const next = new Set(idsRef.current)
    toAdd.forEach(id => next.add(id))
    setAndSync(next)
    try {
      await Promise.all(toAdd.map(id => api.addToWatchlist(id)))
    } catch {
      const revert = new Set(idsRef.current)
      toAdd.forEach(id => revert.delete(id))
      setAndSync(revert)
    }
  }, [])

  return (
    <WatchlistContext.Provider value={{ ids, toggle, addAll }}>
      {children}
    </WatchlistContext.Provider>
  )
}

export function useWatchlist() {
  return useContext(WatchlistContext) ?? { ids: new Set(), toggle: () => {}, addAll: () => {} }
}
