const BASE = import.meta.env.VITE_API_URL || ''

async function get(path) {
  const res = await fetch(BASE + path)
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
  return res.json()
}

async function post(path, body = {}) {
  const res = await fetch(BASE + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
  return res.json()
}

async function del(path) {
  const res = await fetch(BASE + path, { method: 'DELETE' })
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
  return res.json()
}

export const api = {
  // Videos
  getVideos:    (params = {}) => get('/api/videos?' + new URLSearchParams(params)),
  getFeatured:  () => get('/api/videos/featured'),
  getVideo:     (id) => get(`/api/videos/${id}`),
  getCategories: () => get('/api/categories'),
  getPlaylists: () => get('/api/playlists'),
  search:       (q) => get(`/api/videos/search?q=${encodeURIComponent(q)}`),
  refresh:      () => post('/api/refresh'),

  // Library settings
  getSettings:   () => get('/api/settings'),
  saveSettings:  (data) => post('/api/settings', data),
  getScanStatus: () => get('/api/scan-status'),
  browseFs:      (path = '') => get('/api/fs/browse?' + new URLSearchParams(path ? { path } : {})),
  browseLibrary: (path = '') => get('/api/browse?' + new URLSearchParams(path ? { path } : {})),
  getYtCookies:  () => get('/api/settings/yt-cookies'),
  saveYtCookies: (data) => post('/api/settings/yt-cookies', data),

  // Profiles
  getProfiles:    () => get('/api/profiles'),
  getActiveProfile: () => get('/api/profiles/active'),
  createProfile:  (data) => post('/api/profiles', data),
  selectProfile:  (id) => post(`/api/profiles/${id}/select`),
  deleteProfile:  (id) => del(`/api/profiles/${id}`),

  // Progress & watchlist
  getVideoStatus:       (videoId) => get(`/api/progress/${videoId}`),
  getAllProgress:        () => get('/api/progress/all'),
  saveProgress:         (videoId, data) => post(`/api/progress/${videoId}`, data),
  deleteProgress:       (videoId) => del(`/api/progress/${videoId}`),
  dismissFromCW:        (videoId) => del(`/api/continue-watching/${videoId}`),
  getContinueWatching:  () => get('/api/continue-watching'),
  getWatchlist:         () => get('/api/watchlist'),
  addToWatchlist:       (videoId) => post(`/api/watchlist/${videoId}`),
  removeFromWatchlist:  (videoId) => del(`/api/watchlist/${videoId}`),
  addDownload:          (url) => post('/api/downloads', { url }),
  addYouTubeDownload:   (url) => post('/api/downloads/youtube', { url }),
  addTorrentDownload:   (url) => post('/api/downloads/torrent', { url }),
  getDownloads:         () => get('/api/downloads'),
  retryDownload:        (id) => post(`/api/downloads/${id}/retry`, {}),
  retrySubDownload:     (itemId, subId) => post(`/api/downloads/${itemId}/items/${subId}/retry`, {}),
  deleteDownload:       (id) => del(`/api/downloads/${id}`),

  // URLs
  thumbnailUrl: (id) => `${BASE}/api/thumbnail/${id}`,
  streamUrl:    (id) => `${BASE}/api/stream/${id}`,
  getStreamInfo: (id) => get(`/api/stream/${id}/info`),
  hlsUrl:       (id, variant) => `${BASE}/api/stream/${id}/hls/${variant}/index.m3u8`,
  subUrl:       (id, subIdx) => `${BASE}/api/stream/${id}/subs/${subIdx}.vtt`,
}
