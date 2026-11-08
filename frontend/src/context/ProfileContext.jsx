import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api } from '../api'

const ProfileContext = createContext(null)

export function ProfileProvider({ children }) {
  const [profile, setProfile]   = useState(null)
  const [profiles, setProfiles] = useState([])
  const [loading, setLoading]   = useState(true)

  const refresh = useCallback(async () => {
    try {
      const [activeRes, listRes] = await Promise.all([
        api.getActiveProfile(),
        api.getProfiles(),
      ])
      setProfile(activeRes.profile || null)
      setProfiles(listRes.profiles || [])
    } catch {
      setProfile(null)
      setProfiles([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { refresh() }, [refresh])

  const select = useCallback(async (profileId) => {
    await api.selectProfile(profileId)
    await refresh()
  }, [refresh])

  // App should block until a profile is chosen
  const needsSelection = !loading && profile === null

  return (
    <ProfileContext.Provider value={{ profile, profiles, loading, needsSelection, refresh, select }}>
      {children}
    </ProfileContext.Provider>
  )
}

export function useProfile() {
  return useContext(ProfileContext)
}
