import { useState, useCallback, useEffect, useRef } from 'react'
import { Link, useNavigate, useLocation } from 'react-router-dom'
import { useProfile } from '../context/ProfileContext'
import { api } from '../api'
import styles from './Navbar.module.css'

export default function Navbar({ onSettings, onProfiles }) {
  const { profile } = useProfile()

  // ── search ────────────────────────────────────────────────────────
  const [query, setQuery] = useState('')
  const [suggestions, setSuggestions] = useState([])
  const [overlayOpen, setOverlayOpen] = useState(false)
  const [searchLoading, setSearchLoading] = useState(false)
  const debounceRef = useRef(null)
  const inputRef = useRef(null)

  // ── downloads ─────────────────────────────────────────────────────
  const [dlMenuOpen, setDlMenuOpen]     = useState(false)
  const [dlDialogOpen, setDlDialogOpen] = useState(false)
  const [dlUrl, setDlUrl]               = useState('')
  const [dlSubmitting, setDlSubmitting] = useState(false)
  const [dlError, setDlError]           = useState('')
  const [dlSavePath, setDlSavePath]     = useState('')
  // YouTube dialog
  const [ytDialogOpen, setYtDialogOpen] = useState(false)
  const [ytUrl, setYtUrl]               = useState('')
  const [ytSubmitting, setYtSubmitting] = useState(false)
  const [ytError, setYtError]           = useState('')
  const [ytSavePath, setYtSavePath]     = useState('')
  // Torrent dialog
  const [trDialogOpen, setTrDialogOpen] = useState(false)
  const [trUrl, setTrUrl]               = useState('')
  const [trSubmitting, setTrSubmitting] = useState(false)
  const [trError, setTrError]           = useState('')
  const [trSavePath, setTrSavePath]     = useState('')
  // Shared folder list for all download dialogs
  const [dlFolders, setDlFolders]       = useState([])
  // Upload dialog
  const [upDialogOpen, setUpDialogOpen] = useState(false)
  const [upFiles, setUpFiles]           = useState([])
  const [upSubmitting, setUpSubmitting] = useState(false)
  const [upError, setUpError]           = useState('')
  const [upFolder, setUpFolder]         = useState('')
  const [upFolders, setUpFolders]       = useState([])
  const upInputRef = useRef(null)
  const dlMenuRef = useRef(null)

  const loadDlFolders = useCallback(() => {
    api.listUploadFolders().then(r => setDlFolders(r.folders || [])).catch(() => {})
  }, [])

  const navigate  = useNavigate()
  const location  = useLocation()

  // Close search overlay on route change
  useEffect(() => {
    setOverlayOpen(false)
    setQuery('')
    setSuggestions([])
    setDlMenuOpen(false)
  }, [location.pathname])

  // Debounced live search
  useEffect(() => {
    clearTimeout(debounceRef.current)
    if (query.trim().length < 2) { setSuggestions([]); setSearchLoading(false); return }
    setSearchLoading(true)
    debounceRef.current = setTimeout(async () => {
      try {
        const res = await api.search(query.trim())
        setSuggestions((res.videos || []).slice(0, 8))
      } catch { setSuggestions([]) }
      finally { setSearchLoading(false) }
    }, 220)
  }, [query])

  const openSearch = useCallback(() => {
    setOverlayOpen(true)
    setTimeout(() => inputRef.current?.focus(), 30)
  }, [])
  const closeSearch = useCallback(() => {
    setOverlayOpen(false); setQuery(''); setSuggestions([])
  }, [])
  const submitSearch = useCallback((e) => {
    e?.preventDefault()
    if (query.trim()) { navigate(`/search?q=${encodeURIComponent(query.trim())}`); closeSearch() }
  }, [query, navigate, closeSearch])
  const pickResult = useCallback((video) => {
    navigate(`/watch/${video.id}`); closeSearch()
  }, [navigate, closeSearch])

  // Keyboard shortcuts
  useEffect(() => {
    const handler = (e) => {
      if (e.key === 'Escape') { closeSearch(); setDlMenuOpen(false) }
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') { e.preventDefault(); openSearch() }
    }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [closeSearch, openSearch])

  // Close dl dropdown when clicking outside
  useEffect(() => {
    const handler = (e) => {
      if (dlMenuRef.current && !dlMenuRef.current.contains(e.target)) setDlMenuOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  const handleDownload = useCallback(async () => {
    if (!dlUrl.trim()) { setDlError('Please enter a URL'); return }
    setDlSubmitting(true); setDlError('')
    setDlDialogOpen(false); setDlUrl(''); setDlSavePath('')
    try {
      await api.addDownload(dlUrl.trim(), dlSavePath)
      navigate('/downloads')
    } catch (e) {
      setDlUrl(dlUrl); setDlDialogOpen(true)
      setDlError(e.message || 'Failed to start download')
    } finally { setDlSubmitting(false) }
  }, [dlUrl, dlSavePath, navigate])

  const handleYouTubeDownload = useCallback(async () => {
    if (!ytUrl.trim()) { setYtError('Please enter a YouTube URL'); return }
    setYtSubmitting(true); setYtError('')
    setYtDialogOpen(false); setYtUrl(''); setYtSavePath('')
    try {
      await api.addYouTubeDownload(ytUrl.trim(), ytSavePath)
      navigate('/downloads')
    } catch (e) {
      setYtUrl(ytUrl); setYtDialogOpen(true)
      setYtError(e.message || 'Failed to start download')
    } finally { setYtSubmitting(false) }
  }, [ytUrl, ytSavePath, navigate])

  const handleTorrentDownload = useCallback(async () => {
    if (!trUrl.trim()) { setTrError('Please enter a magnet link or .torrent file path'); return }
    setTrSubmitting(true); setTrError('')
    try {
      await api.addTorrentDownload(trUrl.trim(), trSavePath)
      setTrDialogOpen(false); setTrUrl(''); setTrSavePath(''); setTrError('')
      navigate('/downloads')
    } catch (e) {
      setTrError(e.message || 'Failed to start download')
    } finally { setTrSubmitting(false) }
  }, [trUrl, trSavePath, navigate])

  const handleUpload = useCallback(async () => {
    if (!upFiles.length) { setUpError('Please select at least one video'); return }
    setUpSubmitting(true); setUpError('')
    try {
      const { items } = await api.prepareUploads(
        upFiles.map(f => ({ name: f.name, size: f.size })),
        upFolder,
      )
      setUpDialogOpen(false); setUpFiles([]); setUpFolder('')
      navigate('/downloads')
      // Upload sequentially in background — fetch continues after navigation
      ;(async () => {
        for (let i = 0; i < items.length; i++) {
          try { await api.uploadFile(items[i].id, upFiles[i]) } catch {}
        }
      })()
    } catch (e) {
      setUpError(e.message || 'Failed to start upload')
    } finally { setUpSubmitting(false) }
  }, [upFiles, upFolder, navigate])

  const isActive = (path) =>
    path === '/' ? location.pathname === '/' : location.pathname.startsWith(path)

  return (
    <>
      <nav className={styles.nav}>
        {/* Left */}
        <div className={styles.left}>
          <Link to="/" className={styles.logo}>▶ LocalOtt</Link>
          <Link to="/" className={`${styles.link} ${isActive('/') ? styles.linkActive : ''}`}>Home</Link>
          {profile && (
            <Link to="/watchlist" className={`${styles.link} ${isActive('/watchlist') ? styles.linkActive : ''}`}>Watchlist</Link>
          )}
          <Link to="/playlists" className={`${styles.link} ${isActive('/playlists') ? styles.linkActive : ''}`}>Playlists</Link>
          <Link to="/browse" className={`${styles.link} ${isActive('/browse') ? styles.linkActive : ''}`}>Browse</Link>
        </div>

        {/* Center — search */}
        <div className={styles.center}>
          <button className={styles.searchBar} onClick={openSearch} aria-label="Search">
            <SearchIcon />
            <span className={styles.searchPlaceholder}>Search videos…</span>
            <kbd className={styles.searchKbd}>⌘K</kbd>
          </button>
        </div>

        {/* Right */}
        <div className={styles.right}>
          {/* Mobile-only search trigger (center bar is hidden on small screens) */}
          <button className={`${styles.iconBtn} ${styles.mobileSearchBtn}`} onClick={openSearch} title="Search" aria-label="Search">
            <SearchIcon />
          </button>

          {profile && (
            <button className={styles.profilePill} onClick={onProfiles} title="Switch profile">
              <span className={styles.pillAvatar} style={{ background: profile.color }}>{profile.avatar}</span>
              <span className={styles.pillName}>{profile.name}</span>
              <ChevronDownIcon />
            </button>
          )}

          {/* Download button + dropdown */}
          <div className={styles.dlWrap} ref={dlMenuRef}>
            <button
              className={`${styles.iconBtn} ${dlMenuOpen ? styles.iconBtnActive : ''}`}
              onClick={() => setDlMenuOpen(o => !o)}
              title="Downloads"
            >
              <DownloadIcon />
            </button>
            {dlMenuOpen && (
              <div className={styles.dlMenu}>
                <button className={styles.dlMenuItem} style={{'--i':0}} onClick={() => { setDlMenuOpen(false); navigate('/downloads') }}>
                  <QueueIcon /> Status
                </button>
                <button className={styles.dlMenuItem} style={{'--i':1}} onClick={() => { setDlMenuOpen(false); setYtDialogOpen(true); loadDlFolders() }}>
                  <YouTubeIcon /> YouTube
                </button>
                <button className={styles.dlMenuItem} style={{'--i':2}} onClick={() => { setDlMenuOpen(false); setTrDialogOpen(true); loadDlFolders() }}>
                  <TorrentIcon /> Torrent
                </button>
                <button className={styles.dlMenuItem} style={{'--i':3}} onClick={() => { setDlMenuOpen(false); setDlDialogOpen(true); loadDlFolders() }}>
                  <LinkIcon /> Direct link
                </button>
                <button className={styles.dlMenuItem} style={{'--i':4}} onClick={() => {
                  setDlMenuOpen(false)
                  setUpDialogOpen(true)
                  api.listUploadFolders().then(r => setUpFolders(r.folders || [])).catch(() => {})
                }}>
                  <UploadIcon /> Upload video
                </button>
              </div>
            )}
          </div>

          <button className={styles.iconBtn} onClick={onSettings} title="Settings">
            <SettingsIcon />
          </button>
        </div>
      </nav>

      {/* ── Search overlay ────────────────────────────────────────────── */}
      {overlayOpen && (
        <div className={styles.searchOverlay} onClick={e => e.target === e.currentTarget && closeSearch()}>
          <div className={styles.searchModal}>
            <form onSubmit={submitSearch} className={styles.searchModalForm}>
              <SearchIcon />
              <input
                ref={inputRef}
                value={query}
                onChange={e => setQuery(e.target.value)}
                placeholder="Search videos, categories…"
                className={styles.searchModalInput}
                autoComplete="off"
              />
              {query && (
                <button type="button" className={styles.clearBtn} onClick={() => { setQuery(''); setSuggestions([]); inputRef.current?.focus() }}>
                  <CloseIcon />
                </button>
              )}
            </form>

            {query.trim() ? (
              <div className={styles.results}>
                {searchLoading ? (
                  <div className={styles.resultsEmpty}>Searching…</div>
                ) : suggestions.length === 0 ? (
                  <div className={styles.resultsEmpty}>No results for "<strong>{query}</strong>"</div>
                ) : (
                  <>
                    <div className={styles.resultsHeader}>
                      {suggestions.length}{suggestions.length === 8 ? '+' : ''} result{suggestions.length !== 1 ? 's' : ''}
                      <button className={styles.seeAll} onClick={submitSearch}>See all →</button>
                    </div>
                    {suggestions.map(v => (
                      <button key={v.id} className={styles.resultItem} onClick={() => pickResult(v)}>
                        <div className={styles.resultThumb}>
                          <img src={`/api/thumbnail/${v.id}`} alt="" onError={e => { e.target.style.display = 'none' }} />
                          <span className={styles.resultPlay}>▶</span>
                        </div>
                        <div className={styles.resultInfo}>
                          <span className={styles.resultTitle}>{v.title}</span>
                          <span className={styles.resultMeta}>
                            {v.category}{v.duration ? ` · ${fmtDur(v.duration)}` : ''}{v.extension ? ` · ${v.extension.toUpperCase()}` : ''}
                          </span>
                        </div>
                      </button>
                    ))}
                  </>
                )}
              </div>
            ) : (
              <div className={styles.resultsEmpty}>Start typing to search your library…</div>
            )}
          </div>
        </div>
      )}

      {/* ── YouTube download dialog ───────────────────────────────────── */}
      {ytDialogOpen && (
        <div className={styles.dlOverlay} onClick={e => e.target === e.currentTarget && setYtDialogOpen(false)}>
          <div className={styles.dlDialog}>
            <div className={styles.dlDialogHead}>
              <YouTubeIcon size={18} />
              <span>YouTube download</span>
              <button className={styles.dlPanelClose} onClick={() => { setYtDialogOpen(false); setYtUrl(''); setYtSavePath(''); setYtError('') }}><CloseIcon /></button>
            </div>
            <div className={styles.dlDialogBody}>
              <label className={styles.dlLabel}>YouTube URL(s)</label>
              <textarea
                className={`${styles.dlInput} ${styles.dlTextarea}`}
                value={ytUrl}
                onChange={e => { setYtUrl(e.target.value); setYtError('') }}
                placeholder={"https://youtube.com/watch?v=...\nhttps://youtube.com/playlist?list=...\nPaste several, separated by new lines, commas, or ;"}
                autoFocus
                rows={4}
                onKeyDown={e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) handleYouTubeDownload() }}
              />
              <div className={styles.upFolderRow}>
                <label className={styles.dlLabel}>Save to</label>
                <select className={styles.upFolderSelect} value={ytSavePath} onChange={e => setYtSavePath(e.target.value)}>
                  <option value="">/ (root downloads folder)</option>
                  {dlFolders.map(f => <option key={f} value={f}>{f.replace(/\\/g, '/')}</option>)}
                </select>
              </div>
              {ytError && <p className={styles.dlErrMsg}>{ytError}</p>}
              <p className={styles.dlHint}>
                Paste one or more video or playlist URLs — separate them with new lines, commas, or semicolons.
                Videos are saved to <code>backend/downloads/</code> and added to your library automatically.
                Playlists download one video at a time.
              </p>
            </div>
            <div className={styles.dlDialogFoot}>
              <button className={styles.dlCancelBtn} onClick={() => { setYtDialogOpen(false); setYtUrl(''); setYtSavePath(''); setYtError('') }}>Cancel</button>
              <button className={styles.dlStartBtn} onClick={handleYouTubeDownload} disabled={ytSubmitting || !ytUrl.trim()}>
                {ytSubmitting ? 'Adding…' : 'Download'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── Torrent dialog ────────────────────────────────────────────── */}
      {trDialogOpen && (
        <div className={styles.dlOverlay} onClick={e => e.target === e.currentTarget && (setTrDialogOpen(false), setTrUrl(''), setTrSavePath(''), setTrError(''))}>
          <div className={styles.dlDialog}>
            <div className={styles.dlDialogHead}>
              <TorrentIcon size={18} />
              <span>Add Torrent</span>
              <button className={styles.dlPanelClose} onClick={() => { setTrDialogOpen(false); setTrUrl(''); setTrSavePath(''); setTrError('') }}><CloseIcon /></button>
            </div>
            <div className={styles.dlDialogBody}>
              <label className={styles.dlLabel}>Magnet link or .torrent file path</label>
              <textarea
                className={`${styles.dlInput} ${styles.dlTextarea}`}
                value={trUrl}
                onChange={e => { setTrUrl(e.target.value); setTrError('') }}
                placeholder={"magnet:?xt=urn:btih:...\nor /path/to/file.torrent"}
                autoFocus
                rows={3}
              />
              <div className={styles.upFolderRow}>
                <label className={styles.dlLabel}>Save to</label>
                <select className={styles.upFolderSelect} value={trSavePath} onChange={e => setTrSavePath(e.target.value)}>
                  <option value="">/ (root downloads folder)</option>
                  {dlFolders.map(f => <option key={f} value={f}>{f.replace(/\\/g, '/')}</option>)}
                </select>
              </div>
              {trError && <p className={styles.dlErrMsg}>{trError}</p>}
              <p className={styles.dlHint}>
                Paste a magnet URI or enter a local <code>.torrent</code> file path.
                Files are saved to <code>backend/downloads/torrents/</code> by default. Requires <code>aria2c</code> (brew install aria2).
              </p>
            </div>
            <div className={styles.dlDialogFoot}>
              <button className={styles.dlCancelBtn} onClick={() => { setTrDialogOpen(false); setTrUrl(''); setTrSavePath(''); setTrError('') }}>Cancel</button>
              <button className={styles.dlStartBtn} onClick={handleTorrentDownload} disabled={trSubmitting || !trUrl.trim()}>
                {trSubmitting ? 'Adding…' : 'Download'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── Direct link dialog ────────────────────────────────────────── */}
      {dlDialogOpen && (
        <div className={styles.dlOverlay} onClick={e => e.target === e.currentTarget && setDlDialogOpen(false)}>
          <div className={styles.dlDialog}>
            <div className={styles.dlDialogHead}>
              <LinkIcon size={18} />
              <span>Direct link download</span>
              <button className={styles.dlPanelClose} onClick={() => { setDlDialogOpen(false); setDlSavePath('') }}><CloseIcon /></button>
            </div>
            <div className={styles.dlDialogBody}>
              <label className={styles.dlLabel}>Video URL(s)</label>
              <textarea
                className={`${styles.dlInput} ${styles.dlTextarea}`}
                value={dlUrl}
                onChange={e => { setDlUrl(e.target.value); setDlError('') }}
                placeholder={"https://example.com/video.mp4\nftp://files.example.com/movie.mkv\n/path/to/file.metalink\nSeparate multiple with new lines, commas, or ;"}
                autoFocus
                rows={4}
                onKeyDown={e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) handleDownload() }}
              />
              <div className={styles.upFolderRow}>
                <label className={styles.dlLabel}>Save to</label>
                <select className={styles.upFolderSelect} value={dlSavePath} onChange={e => setDlSavePath(e.target.value)}>
                  <option value="">/ (root downloads folder)</option>
                  {dlFolders.map(f => <option key={f} value={f}>{f.replace(/\\/g, '/')}</option>)}
                </select>
              </div>
              {dlError && <p className={styles.dlErrMsg}>{dlError}</p>}
              <p className={styles.dlHint}>
                Supports HTTP, HTTPS, FTP, and Metalink (<code>.metalink</code> / <code>.meta4</code> file paths).
                Downloads use <strong>aria2</strong> with up to 16 parallel connections for maximum speed.
                Files are saved to <code>downloads/</code> and added to your library automatically.
              </p>
            </div>
            <div className={styles.dlDialogFoot}>
              <button className={styles.dlCancelBtn} onClick={() => { setDlDialogOpen(false); setDlUrl(''); setDlSavePath(''); setDlError('') }}>Cancel</button>
              <button className={styles.dlStartBtn} onClick={handleDownload} disabled={dlSubmitting || !dlUrl.trim()}>
                {dlSubmitting ? 'Adding…' : 'Download'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── Upload dialog ─────────────────────────────────────────────── */}
      {upDialogOpen && (
        <div className={styles.dlOverlay} onClick={e => e.target === e.currentTarget && (setUpDialogOpen(false), setUpFiles([]), setUpFolder(''), setUpError(''))}>
          <div className={styles.dlDialog}>
            <div className={styles.dlDialogHead}>
              <UploadIcon size={18} />
              <span>Upload videos</span>
              <button className={styles.dlPanelClose} onClick={() => { setUpDialogOpen(false); setUpFiles([]); setUpFolder(''); setUpError('') }}><CloseIcon /></button>
            </div>
            <div className={styles.dlDialogBody}>
              <div
                className={styles.upDropzone}
                onClick={() => upInputRef.current?.click()}
                onDragOver={e => { e.preventDefault(); e.currentTarget.classList.add(styles.upDropzoneOver) }}
                onDragLeave={e => e.currentTarget.classList.remove(styles.upDropzoneOver)}
                onDrop={e => {
                  e.preventDefault()
                  e.currentTarget.classList.remove(styles.upDropzoneOver)
                  const VIDEO_EXTS = new Set([
                    'mp4','mkv','avi','mov','wmv','flv','webm','m4v',
                    'mpg','mpeg','mpe','mpv','mp2v','m1v','m2v',
                    'ts','m2ts','mts','tp','trp',
                    '3gp','3g2','mod','tod','qt','asf','wtv',
                    'f4v','f4p','vob','vro','ogv','ogm','ogg','mk3d',
                    'mxf','dv','gxf','rm','rmvb','divx','xvid',
                    'h264','h265','hevc','264','265','avc','vc1',
                    'yuv','y4m','mjpg','mjpeg','gif',
                    'bik','bk2','smk','fli','flc',
                    'amv','nsv','nut','ivf','drc','cavs','nuv','svi','vid',
                  ])
                  const dropped = Array.from(e.dataTransfer.files).filter(f => {
                    const ext = f.name.split('.').pop()?.toLowerCase() ?? ''
                    return f.type.startsWith('video/') || VIDEO_EXTS.has(ext)
                  })
                  if (dropped.length) setUpFiles(prev => [...prev, ...dropped])
                }}
              >
                <UploadIcon size={28} />
                <span>Click or drag &amp; drop video files here</span>
                <span className={styles.upDropzoneHint}>MP4, MKV, AVI, MOV, WebM, MKV, MPEG, VOB, 3GP and more…</span>
              </div>
              <input
                ref={upInputRef}
                type="file"
                accept="video/*,.mkv,.avi,.mov,.wmv,.flv,.webm,.m4v,.mpg,.mpeg,.mpe,.m1v,.m2v,.ts,.m2ts,.mts,.tp,.trp,.3gp,.3g2,.mod,.tod,.qt,.asf,.wtv,.f4v,.f4p,.vob,.vro,.ogv,.ogm,.ogg,.mk3d,.mxf,.dv,.gxf,.rm,.rmvb,.divx,.xvid,.h264,.h265,.hevc,.264,.265,.avc,.vc1,.yuv,.y4m,.mjpg,.mjpeg,.gif,.bik,.bk2,.smk,.fli,.flc,.amv,.nsv,.nut,.ivf,.drc,.cavs,.nuv,.svi,.vid"
                multiple
                style={{ display: 'none' }}
                onChange={e => {
                  const picked = Array.from(e.target.files || [])
                  if (picked.length) setUpFiles(prev => [...prev, ...picked])
                  e.target.value = ''
                }}
              />
              {upFiles.length > 0 && (
                <ul className={styles.upFileList}>
                  {upFiles.map((f, i) => (
                    <li key={i} className={styles.upFileItem}>
                      <span className={styles.upFileName}>{f.name}</span>
                      <span className={styles.upFileSize}>{fmtBytes(f.size)}</span>
                      <button
                        className={styles.upFileRemove}
                        onClick={() => setUpFiles(prev => prev.filter((_, j) => j !== i))}
                        title="Remove"
                      >×</button>
                    </li>
                  ))}
                </ul>
              )}
              <div className={styles.upFolderRow}>
                <label className={styles.dlLabel}>Save to</label>
                <select
                  className={styles.upFolderSelect}
                  value={upFolder}
                  onChange={e => setUpFolder(e.target.value)}
                >
                  <option value="">/ (root downloads folder)</option>
                  {upFolders.map(f => (
                    <option key={f} value={f}>{f.replace(/\\/g, '/')}</option>
                  ))}
                </select>
              </div>
              {upError && <p className={styles.dlErrMsg}>{upError}</p>}
              {upFiles.length > 0 && (
                <p className={styles.dlHint}>
                  {upFiles.length} file{upFiles.length !== 1 ? 's' : ''} selected
                  {upFolder ? ` · saving to /${upFolder}` : ' · saving to root downloads folder'}
                </p>
              )}
            </div>
            <div className={styles.dlDialogFoot}>
              <button className={styles.dlCancelBtn} onClick={() => { setUpDialogOpen(false); setUpFiles([]); setUpError('') }}>Cancel</button>
              <button className={styles.dlStartBtn} onClick={handleUpload} disabled={upSubmitting || !upFiles.length}>
                {upSubmitting ? 'Starting…' : `Upload${upFiles.length > 1 ? ` ${upFiles.length} files` : ''}`}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}

function fmtDur(s) {
  if (!s) return ''
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = Math.floor(s % 60)
  return h > 0 ? `${h}:${String(m).padStart(2,'0')}:${String(sec).padStart(2,'0')}` : `${m}:${String(sec).padStart(2,'0')}`
}
function fmtBytes(b) {
  if (!b) return '0 B'
  if (b < 1024) return `${b} B`
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`
  if (b < 1024 * 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(1)} MB`
  return `${(b / (1024 * 1024 * 1024)).toFixed(2)} GB`
}
function fmtEta(s) {
  if (!s || s <= 0) return ''
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60), sec = s % 60
  return sec > 0 ? `${m}m ${sec}s` : `${m}m`
}

function SettingsIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="3"/>
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>
    </svg>
  )
}
function SearchIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/>
    </svg>
  )
}
function ChevronDownIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
      <polyline points="6 9 12 15 18 9"/>
    </svg>
  )
}
function CloseIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
      <line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>
    </svg>
  )
}
function DownloadIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
      <line x1="12" y1="5" x2="12" y2="19"/>
      <line x1="5" y1="12" x2="19" y2="12"/>
    </svg>
  )
}
function QueueIcon({ size = 16 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <line x1="8" y1="6" x2="21" y2="6"/>
      <line x1="8" y1="12" x2="21" y2="12"/>
      <line x1="8" y1="18" x2="21" y2="18"/>
      <line x1="3" y1="6" x2="3.01" y2="6"/>
      <line x1="3" y1="12" x2="3.01" y2="12"/>
      <line x1="3" y1="18" x2="3.01" y2="18"/>
    </svg>
  )
}
function LinkIcon({ size = 16 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>
      <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>
    </svg>
  )
}
function YouTubeIcon({ size = 16 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor">
      <path d="M23.5 6.2a3.01 3.01 0 0 0-2.12-2.13C19.54 3.6 12 3.6 12 3.6s-7.54 0-9.38.47A3.01 3.01 0 0 0 .5 6.2C0 8.05 0 12 0 12s0 3.95.5 5.8a3.01 3.01 0 0 0 2.12 2.13C4.46 20.4 12 20.4 12 20.4s7.54 0 9.38-.47a3.01 3.01 0 0 0 2.12-2.13C24 15.95 24 12 24 12s0-3.95-.5-5.8zM9.75 15.5V8.5l6.5 3.5-6.5 3.5z"/>
    </svg>
  )
}
function TorrentIcon({ size = 16 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20z"/>
      <path d="M8 12l4-4 4 4"/>
      <path d="M12 8v8"/>
    </svg>
  )
}
function UploadIcon({ size = 16 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
      <polyline points="17 8 12 3 7 8"/>
      <line x1="12" y1="3" x2="12" y2="15"/>
    </svg>
  )
}
