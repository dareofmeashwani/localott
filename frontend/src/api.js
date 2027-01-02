const BASE = import.meta.env.VITE_API_URL || ''

// LAN-accessible base URL — Cast receivers are separate LAN devices that
// cannot reach localhost/127.0.0.1. Fetched once at startup.
let _lanBase = null
;(async () => {
  try {
    const r = await fetch(BASE + '/api/server-info')
    const d = await r.json()
    if (d.lan_url) _lanBase = d.lan_url
  } catch {}
})()

// A bare IPv4 literal like 192.168.1.50 is the one host form a Chromecast on
// the same LAN can always reach without DNS/mDNS. localhost, .local names, and
// any other hostname are NOT routable from the (separate) Cast device.
function isIpv4(h) {
  return /^\d{1,3}(\.\d{1,3}){3}$/.test(h)
}

// Absolute base for media URLs sent to Cast receivers.
function mediaBase() {
  if (import.meta.env.VITE_API_URL) return import.meta.env.VITE_API_URL
  // Whenever the page isn't served from a bare IPv4 (localhost on the Mac dev
  // box, or a raspberrypi.local / hostname URL on the Pi), substitute the
  // server-reported LAN IP so Cast media URLs are always routable.
  if (_lanBase && !isIpv4(window.location.hostname)) return _lanBase
  return window.location.origin
}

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

async function put(path, body = {}) {
  const res = await fetch(BASE + path, {
    method: 'PUT',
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
  downloadVideoUrl: (id) => `${BASE}/api/videos/${id}/download`,
  getCategories: () => get('/api/categories'),
  getPlaylists: () => get('/api/playlists'),

  // User playlists (create / edit / delete / reorder)
  getUserPlaylists:       () => get('/api/user-playlists'),
  getUserPlaylist:        (id) => get(`/api/user-playlists/${id}`),
  createUserPlaylist:     (title) => post('/api/user-playlists', { title }),
  updateUserPlaylist:     (id, title) => put(`/api/user-playlists/${id}`, { title }),
  deleteUserPlaylist:     (id) => del(`/api/user-playlists/${id}`),
  addToUserPlaylist:      (id, videoIds) => post(`/api/user-playlists/${id}/videos`, { video_ids: videoIds }),
  removeFromUserPlaylist: (id, videoId) => del(`/api/user-playlists/${id}/videos/${videoId}`),
  reorderUserPlaylist:    (id, videoIds) => put(`/api/user-playlists/${id}/videos`, { video_ids: videoIds }),
  search:       (q) => get(`/api/videos/search?q=${encodeURIComponent(q)}`),
  refresh:      () => post('/api/refresh'),

  // Library settings
  getSettings:   () => get('/api/settings'),
  saveSettings:  (data) => post('/api/settings', data),
  getScanStatus: () => get('/api/scan-status'),
  browseFs:      (path = '') => get('/api/fs/browse?' + new URLSearchParams(path ? { path } : {})),
  browseLibrary: (path = '') => get('/api/browse?' + new URLSearchParams(path ? { path } : {})),
  deleteFsEntry: (path) => del('/api/browse?' + new URLSearchParams({ path })),
  getYtCookies:  () => get('/api/settings/yt-cookies'),
  saveYtCookies: (data) => post('/api/settings/yt-cookies', data),
  getDownloadDir: () => get('/api/settings/download-dir'),
  saveDownloadDir: (path) => post('/api/settings/download-dir', { path }),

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
  addDownload:          (url, savePath = '') => post('/api/downloads', { url, save_path: savePath }),
  addYouTubeDownload:   (url, savePath = '') => post('/api/downloads/youtube', { url, save_path: savePath }),
  addTorrentDownload:   (url, savePath = '') => post('/api/downloads/torrent', { url, save_path: savePath }),
  getDownloads:         () => get('/api/downloads'),
  retryDownload:        (id) => post(`/api/downloads/${id}/retry`, {}),
  retrySubDownload:     (itemId, subId) => post(`/api/downloads/${itemId}/items/${subId}/retry`, {}),
  renumberPlaylist:     (id) => post(`/api/downloads/${id}/renumber`, {}),
  deleteDownload:       (id) => del(`/api/downloads/${id}`),

  // Uploads
  prepareUploads: (files, subfolder = '') => post('/api/uploads/prepare', { files, subfolder }),
  listUploadFolders: () => get('/api/uploads/folders'),
  uploadFile: (uploadId, file, onProgress) => new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    if (onProgress) {
      xhr.upload.addEventListener('progress', (e) => {
        if (e.lengthComputable) onProgress(Math.round(e.loaded / e.total * 100))
      })
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText))
      else reject(new Error(`${xhr.status} ${xhr.statusText}`))
    }
    xhr.onerror = () => reject(new Error('Upload failed'))
    xhr.open('POST', (BASE || '') + `/api/uploads/${uploadId}`)
    xhr.send(file)
  }),

  // URLs
  thumbnailUrl: (id) => `${BASE}/api/thumbnail/${id}`,
  streamUrl:    (id) => `${mediaBase()}/api/stream/${id}`,
  getStreamInfo: (id) => get(`/api/stream/${id}/info`),
  hlsUrl:       (id, variant) => `${mediaBase()}/api/stream/${id}/hls/${variant}/index.m3u8`,
  subUrl:       (id, subIdx) => `${mediaBase()}/api/stream/${id}/subs/${subIdx}.vtt`,
  vttUrl:       (vttPath) => `${mediaBase()}${vttPath}`,
}
