import { useEffect, useState, useRef, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import styles from './Downloads.module.css'

export default function Downloads() {
  const [downloads, setDownloads] = useState([])
  const [loading, setLoading] = useState(true)
  const pollRef  = useRef(null)
  const navigate = useNavigate()

  const handleDelete = useCallback(async (id) => {
    try {
      await api.deleteDownload(id)
      setDownloads(prev => prev.filter(d => d.id !== id))
    } catch {}
  }, [])

  const handleRetry = useCallback(async (id) => {
    try {
      await api.retryDownload(id)
      setDownloads(prev => prev.map(d =>
        d.id === id ? { ...d, status: 'queued', error: null, progress: 0 } : d
      ))
    } catch {}
  }, [])

  const handleRetrySub = useCallback(async (itemId, subId) => {
    try {
      await api.retrySubDownload(itemId, subId)
      setDownloads(prev => prev.map(d =>
        d.id === itemId
          ? {
              ...d,
              status: d.status === 'done' || d.status === 'error' ? 'queued' : d.status,
              items: (d.items || []).map(s =>
                s.id === subId ? { ...s, status: 'queued', error: null, progress: 0 } : s
              ),
            }
          : d
      ))
    } catch {}
  }, [])

  const handleRenumber = useCallback(async (id) => {
    try {
      await api.renumberPlaylist(id)
    } catch {}
  }, [])

  useEffect(() => {
    let dead = false

    const tick = async () => {
      if (dead || document.hidden) return
      try {
        const res = await api.getDownloads()
        if (dead) return
        const items = res.downloads || []
        setDownloads(items)
        setLoading(false)
        // Only schedule next poll while something is still active/queued
        const hasActive = items.some(d =>
          d.status === 'downloading' || d.status === 'fetching' || d.status === 'queued' || d.status === 'metadata' || d.status === 'uploading'
        )
        if (hasActive) pollRef.current = setTimeout(tick, 1500)
      } catch {
        if (!dead) pollRef.current = setTimeout(tick, 3000)
      } finally {
        if (!dead) setLoading(false)
      }
    }

    tick()

    // Resume immediately on tab focus; do nothing on hide
    const onVisibility = () => {
      if (document.hidden) return
      clearTimeout(pollRef.current)
      tick()
    }
    document.addEventListener('visibilitychange', onVisibility)

    return () => {
      dead = true
      clearTimeout(pollRef.current)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [])

  const active   = downloads.filter(d => d.status === 'downloading' || d.status === 'fetching' || d.status === 'uploading').length
  const done     = downloads.filter(d => d.status === 'done').length
  const queued   = downloads.filter(d => d.status === 'queued').length
  const failed   = downloads.filter(d => d.status === 'error').length

  return (
    <main className={`page ${styles.page}`}>
      <div className={styles.header}>
        <div className={styles.headerLeft}>
          <div className={styles.iconWrap}><DownloadIcon size={22} /></div>
          <div>
            <h1 className={styles.heading}>Download Status</h1>
            {!loading && <p className={styles.sub}>{downloads.length} item{downloads.length !== 1 ? 's' : ''} in queue</p>}
          </div>
        </div>
        {downloads.length > 0 && (
          <div className={styles.stats}>
            {active > 0  && <Stat label="Downloading" value={active}  color="purple" />}
            {queued > 0  && <Stat label="Queued"      value={queued}  color="gray"   />}
            {done > 0    && <Stat label="Done"        value={done}    color="green"  />}
            {failed > 0  && <Stat label="Failed"      value={failed}  color="red"    />}
          </div>
        )}
      </div>

      {loading ? (
        <div className={styles.list}>
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className={styles.skeletonCard} style={{ animationDelay: `${i * 80}ms` }} />
          ))}
        </div>
      ) : downloads.length === 0 ? (
        <div className={styles.empty}>
          <div className={styles.emptyIcon}><DownloadIcon size={40} /></div>
          <h2 className={styles.emptyTitle}>No downloads yet</h2>
          <p className={styles.emptySub}>Use the download button in the navbar to add a video via YouTube or direct link.</p>
        </div>
      ) : (
        <div className={styles.list}>
          {downloads.map((d, i) =>
            d.source === 'youtube'
              ? <YouTubeCard key={d.id} d={d} idx={i} onDelete={handleDelete} onRetry={handleRetry} onRetrySub={handleRetrySub} onRenumber={handleRenumber} navigate={navigate} />
              : d.source === 'torrent'
              ? <TorrentCard key={d.id} d={d} idx={i} onDelete={handleDelete} onRetry={handleRetry} />
              : d.source === 'aria2'
              ? <Aria2Card key={d.id} d={d} idx={i} onDelete={handleDelete} onRetry={handleRetry} navigate={navigate} />
              : d.source === 'upload'
              ? <UploadCard key={d.id} d={d} idx={i} onDelete={handleDelete} navigate={navigate} />
              : <DownloadCard key={d.id} d={d} idx={i} onDelete={handleDelete} onRetry={handleRetry} navigate={navigate} />
          )}
        </div>
      )}
    </main>
  )
}

// ── Direct-link download card ─────────────────────────────────────────────────

function DownloadCard({ d, idx = 0, onDelete, onRetry, navigate }) {
  const isActive = d.status === 'downloading'
  const isDone   = d.status === 'done'
  const isError  = d.status === 'error'
  const isQueued = d.status === 'queued'

  return (
    <div className={`${styles.card} ${isActive ? styles.cardActive : ''}`} style={{ '--i': idx }}>
      <div className={styles.cardTop}>
        <div className={styles.cardIcon}>
          {isDone   ? <DoneIcon />    :
           isError  ? <ErrorIcon />   :
           isActive ? <SpinnerIcon /> :
                      <QueueIcon />}
        </div>
        <div className={styles.cardInfo}>
          <span className={styles.filename}>{d.filename}</span>
          <span className={styles.urlRow}>
            <span className={styles.url}>{d.url}</span>
            <CopyLinkButton url={d.url} />
          </span>
        </div>
        <span className={`${styles.badge} ${styles['badge_' + d.status]}`}>{d.status}</span>
        {isDone && d.video_id && (
          <button className={styles.playBtn} onClick={() => navigate(`/watch/${d.video_id}`)} title="Play video">
            <PlayIcon />
          </button>
        )}
        {isError && (
          <button className={styles.retryBtn} onClick={() => onRetry(d.id)} title="Retry download">
            <RetryIcon />
          </button>
        )}
        <button
          className={`${styles.deleteBtn} ${isActive ? styles.deleteBtnCancel : ''}`}
          onClick={() => onDelete(d.id)}
          title={isActive ? 'Cancel download' : 'Remove'}
        >
          <TrashIcon />
        </button>
      </div>

      {(isActive || isDone) && (
        <div className={styles.progressWrap}>
          <div className={styles.progressTrack}>
            <div
              className={`${styles.progressFill} ${isDone ? styles.progressDone : ''}`}
              style={{ width: `${d.progress}%` }}
            />
          </div>
          <span className={styles.percent}>{d.progress}%</span>
        </div>
      )}

      <div className={styles.cardMeta}>
        {isActive && (
          <>
            <MetaChip>{fmtBytes(d.size_done)}{d.size_total ? ` / ${fmtBytes(d.size_total)}` : ''}</MetaChip>
            {d.speed_bps > 0 && <MetaChip accent>{fmtBytes(d.speed_bps)}/s</MetaChip>}
            {d.eta_seconds > 0 && <MetaChip>{fmtEta(d.eta_seconds)} left</MetaChip>}
            {d.parallel && <MetaChip>4× parallel</MetaChip>}
          </>
        )}
        {isDone && d.size_total > 0 && <MetaChip>{fmtBytes(d.size_total)}</MetaChip>}
        {isDone && d.completed_at && <MetaChip>Completed {fmtRelative(d.completed_at)}</MetaChip>}
        {isQueued && <MetaChip>Waiting in queue</MetaChip>}
        {isError && <span className={styles.errMsg}>{d.error}</span>}
        <MetaChip muted>Added {fmtRelative(d.added_at)}</MetaChip>
      </div>
    </div>
  )
}

// ── YouTube download card ─────────────────────────────────────────────────────

function YouTubeCard({ d, idx = 0, onDelete, onRetry, onRetrySub, onRenumber, navigate }) {
  const isActive   = d.status === 'downloading' || d.status === 'fetching'
  const isDone     = d.status === 'done'
  const isError    = d.status === 'error'
  const isPlaylist = d.type === 'playlist'

  // Auto-expand while downloading; collapse when done/error
  const [expanded, setExpanded] = useState(false)
  useEffect(() => {
    if (isActive) setExpanded(true)
  }, [isActive])

  const statusLabel = d.status === 'fetching' ? 'fetching' : d.status

  // For single videos, the video_id lives on the only sub-item
  const singleVideoId = !isPlaylist && isDone && d.items?.length === 1
    ? d.items[0]?.video_id
    : null

  return (
    <div className={`${styles.card} ${styles.ytCard} ${isActive ? styles.cardActive : ''}`} style={{ '--i': idx }}>
      <div className={styles.cardTop}>
        <div className={`${styles.cardIcon} ${styles.ytIcon}`}>
          {isDone   ? <DoneIcon />    :
           isError  ? <ErrorIcon />   :
           isActive ? <SpinnerIcon /> :
                      <QueueIcon />}
        </div>
        <div className={styles.cardInfo}>
          <div className={styles.ytTitleRow}>
            <span className={styles.filename}>{d.title !== d.url ? d.title : 'YouTube'}</span>
            <span className={styles.ytBadge}>{isPlaylist ? `Playlist · ${d.total_count} videos` : 'Video'}</span>
          </div>
          <span className={styles.urlRow}>
            <span className={styles.url}>{d.url}</span>
            <CopyLinkButton url={d.url} />
          </span>
        </div>
        <span className={`${styles.badge} ${styles['badge_' + statusLabel]}`}>{statusLabel}</span>
        {singleVideoId && (
          <button className={styles.playBtn} onClick={() => navigate(`/watch/${singleVideoId}`)} title="Play video">
            <PlayIcon />
          </button>
        )}
        {isError && (
          <button className={styles.retryBtn} onClick={() => onRetry(d.id)} title="Retry download">
            <RetryIcon />
          </button>
        )}
        {isPlaylist && isDone && (
          <button className={styles.retryBtn} onClick={() => onRenumber(d.id)} title="Add sequence numbers to filenames">
            <RenumberIcon />
          </button>
        )}
        {isPlaylist && d.items.length > 0 && (
          <button
            className={styles.expandBtn}
            onClick={() => setExpanded(e => !e)}
            title={expanded ? 'Collapse' : 'Expand'}
          >
            <ChevronIcon open={expanded} />
          </button>
        )}
        <button
          className={`${styles.deleteBtn} ${isActive ? styles.deleteBtnCancel : ''}`}
          onClick={() => onDelete(d.id)}
          title={isActive ? 'Cancel' : 'Remove'}
        >
          <TrashIcon />
        </button>
      </div>

      {/* Overall progress */}
      {(isActive || isDone || d.progress > 0) && (
        <div className={styles.progressWrap}>
          <div className={styles.progressTrack}>
            <div
              className={`${styles.progressFill} ${isDone ? styles.progressDone : ''}`}
              style={{ width: `${d.progress}%` }}
            />
          </div>
          <span className={styles.percent}>{d.progress}%</span>
        </div>
      )}

      {/* Summary chips */}
      <div className={styles.cardMeta}>
        {isPlaylist && (
          <MetaChip accent={isActive}>{d.done_count} / {d.total_count} done</MetaChip>
        )}
        {isActive && d.speed_bps > 0 && <MetaChip accent>{fmtBytes(d.speed_bps)}/s</MetaChip>}
        {isActive && d.eta_seconds > 0 && <MetaChip>{fmtEta(d.eta_seconds)} left</MetaChip>}
        {isDone && d.completed_at && <MetaChip>Completed {fmtRelative(d.completed_at)}</MetaChip>}
        {(isError || d.error) && <span className={styles.errMsg}>{d.error}</span>}
        <MetaChip muted>Added {fmtRelative(d.added_at)}</MetaChip>
      </div>

      {/* Expandable playlist sub-items */}
      {isPlaylist && expanded && d.items.length > 0 && (
        <div className={styles.ytItems}>
          {d.items.map((item, i) => (
            <YouTubeSubItem key={item.id} item={item} index={i} parentId={d.id} onRetrySub={onRetrySub} navigate={navigate} />
          ))}
        </div>
      )}
    </div>
  )
}

function YouTubeSubItem({ item, index, parentId, onRetrySub, navigate }) {
  const isActive = item.status === 'downloading'
  const isDone   = item.status === 'done'
  const isError  = item.status === 'error'

  return (
    <div className={`${styles.ytItem} ${isActive ? styles.ytItemActive : ''}`} style={{ '--i': Math.min(index, 30) }}>
      <div className={styles.ytItemNum}>{index + 1}</div>
      <div className={styles.ytItemBody}>
        <div className={styles.ytItemTitle}>{item.title}</div>
        {isActive && (
          <div className={styles.ytItemProgress}>
            <div className={styles.progressTrack} style={{ height: 4 }}>
              <div className={styles.progressFill} style={{ width: `${item.progress}%` }} />
            </div>
            <span className={styles.ytItemPct}>{item.progress}%</span>
          </div>
        )}
        {isActive && item.speed_bps > 0 && (
          <span className={styles.ytItemSpeed}>{fmtBytes(item.speed_bps)}/s</span>
        )}
        {isError && <span className={styles.ytItemErr}>{item.error}</span>}
      </div>
      {isDone && item.video_id && (
        <button
          className={styles.playBtnSm}
          onClick={() => navigate(`/watch/${item.video_id}`)}
          title="Play"
        >
          <PlayIcon size={12} />
        </button>
      )}
      {isError && onRetrySub && (
        <button
          className={styles.retryBtnSm}
          onClick={() => onRetrySub(parentId, item.id)}
          title="Retry this video"
        >
          <RetryIcon size={12} />
        </button>
      )}
      <span className={`${styles.ytItemBadge} ${styles['ytItemBadge_' + item.status]}`}>
        {isActive ? <SpinnerIcon size={12} /> : isDone ? <DoneIcon size={12} /> : isError ? <ErrorIcon size={12} /> : null}
        {item.status}
      </span>
    </div>
  )
}

// ── Upload card ───────────────────────────────────────────────────────────────

function UploadCard({ d, idx = 0, onDelete, navigate }) {
  const isActive = d.status === 'uploading'
  const isDone   = d.status === 'done'
  const isError  = d.status === 'error'
  const isQueued = d.status === 'queued'

  return (
    <div className={`${styles.card} ${styles.upCard} ${isActive ? styles.cardActive : ''}`} style={{ '--i': idx }}>
      <div className={styles.cardTop}>
        <div className={`${styles.cardIcon} ${styles.upIcon}`}>
          {isDone   ? <DoneIcon />    :
           isError  ? <ErrorIcon />   :
           isActive ? <SpinnerIcon /> :
                      <UploadFileIcon />}
        </div>
        <div className={styles.cardInfo}>
          <span className={styles.filename}>{d.filename || d.title}</span>
          <span className={styles.url}>Local upload</span>
        </div>
        <span className={`${styles.badge} ${styles['badge_' + d.status]}`}>{d.status}</span>
        {isDone && d.video_id && (
          <button className={styles.playBtn} onClick={() => navigate(`/watch/${d.video_id}`)} title="Play video">
            <PlayIcon />
          </button>
        )}
        <button
          className={`${styles.deleteBtn} ${isActive ? styles.deleteBtnCancel : ''}`}
          onClick={() => onDelete(d.id)}
          title="Remove"
        >
          <TrashIcon />
        </button>
      </div>

      {(isActive || isDone || d.progress > 0) && (
        <div className={styles.progressWrap}>
          <div className={styles.progressTrack}>
            <div
              className={`${styles.progressFill} ${isDone ? styles.progressDone : ''}`}
              style={{ width: `${d.progress}%` }}
            />
          </div>
          <span className={styles.percent}>{d.progress}%</span>
        </div>
      )}

      <div className={styles.cardMeta}>
        {isActive && d.speed_bps > 0 && <MetaChip accent>{fmtBytes(d.speed_bps)}/s</MetaChip>}
        {(isActive || isDone) && d.size_total > 0 && (
          <MetaChip>{isActive ? `${fmtBytes(d.size_done)} / ` : ''}{fmtBytes(d.size_total)}</MetaChip>
        )}
        {isDone && d.completed_at && <MetaChip>Uploaded {fmtRelative(d.completed_at)}</MetaChip>}
        {isQueued && <MetaChip>Waiting…</MetaChip>}
        {isError && <span className={styles.errMsg}>{d.error}</span>}
        <MetaChip muted>Added {fmtRelative(d.added_at)}</MetaChip>
      </div>
    </div>
  )
}

// ── aria2 direct download card (HTTP / HTTPS / FTP / Metalink) ───────────────

function Aria2Card({ d, idx = 0, onDelete, onRetry, navigate }) {
  const isActive   = d.status === 'downloading'
  const isDone     = d.status === 'done'
  const isError    = d.status === 'error'
  const isQueued   = d.status === 'queued'
  const isMetalink = d.type === 'metalink'
  const [expanded, setExpanded] = useState(false)
  useEffect(() => { if (isActive && isMetalink) setExpanded(true) }, [isActive, isMetalink])

  const proto = { http: 'HTTP', ftp: 'FTP', metalink: 'METALINK' }[d.type] ?? 'HTTP'

  return (
    <div className={`${styles.card} ${styles.a2Card} ${isActive ? styles.a2CardActive : ''}`} style={{ '--i': idx }}>
      <div className={styles.cardTop}>
        <div className={`${styles.cardIcon} ${styles.a2Icon}`}>
          {isDone   ? <DoneIcon />    :
           isError  ? <ErrorIcon />   :
           isActive ? <SpinnerIcon /> :
                      <LinkIcon />}
        </div>
        <div className={styles.cardInfo}>
          <div className={styles.a2TitleRow}>
            <span className={styles.filename} title={d.title}>
              {d.title !== d.url ? d.title : (d.filename || d.url)}
            </span>
            <span className={styles.a2Badge}>{proto}</span>
          </div>
          <span className={styles.urlRow}>
            <span className={styles.url}>{d.url}</span>
            <CopyLinkButton url={d.url} />
          </span>
        </div>
        <span className={`${styles.badge} ${styles['badge_' + d.status]}`}>{d.status}</span>
        {isDone && d.video_id && (
          <button className={styles.playBtn} onClick={() => navigate(`/watch/${d.video_id}`)} title="Play">
            <PlayIcon />
          </button>
        )}
        {isError && (
          <button className={styles.retryBtn} onClick={() => onRetry(d.id)} title="Retry">
            <RetryIcon />
          </button>
        )}
        {isMetalink && d.files?.length > 0 && (
          <button className={styles.expandBtn} onClick={() => setExpanded(e => !e)} title={expanded ? 'Collapse' : 'Files'}>
            <ChevronIcon open={expanded} />
          </button>
        )}
        <button
          className={`${styles.deleteBtn} ${isActive ? styles.deleteBtnCancel : ''}`}
          onClick={() => onDelete(d.id)}
          title={isActive ? 'Cancel' : 'Remove'}
        >
          <TrashIcon />
        </button>
      </div>

      {(isActive || isDone) && (
        <div className={styles.progressWrap}>
          <div className={styles.progressTrack}>
            <div
              className={`${styles.progressFill} ${isDone ? styles.progressDone : styles.progressA2}`}
              style={{ width: `${d.progress}%` }}
            />
          </div>
          <span className={styles.percent}>{d.progress}%</span>
        </div>
      )}

      <div className={styles.cardMeta}>
        {isActive && (
          <>
            <MetaChip>{fmtBytes(d.size_done)}{d.size_total ? ` / ${fmtBytes(d.size_total)}` : ''}</MetaChip>
            {d.speed_bps  > 0 && <MetaChip accent>{fmtBytes(d.speed_bps)}/s</MetaChip>}
            {d.eta_seconds > 0 && <MetaChip>{fmtEta(d.eta_seconds)} left</MetaChip>}
            {d.connections > 0 && <MetaChip>{d.connections} conn</MetaChip>}
          </>
        )}
        {isDone && d.size_total > 0 && <MetaChip>{fmtBytes(d.size_total)}</MetaChip>}
        {isDone && d.completed_at && <MetaChip>Completed {fmtRelative(d.completed_at)}</MetaChip>}
        {isQueued && <MetaChip>Waiting in queue</MetaChip>}
        {isError && <span className={styles.errMsg}>{d.error}</span>}
        <MetaChip muted>Added {fmtRelative(d.added_at)}</MetaChip>
      </div>

      {expanded && d.files?.length > 0 && (
        <div className={styles.trFiles}>
          {d.files.map((f, i) => (
            <div key={i} className={styles.trFile}>
              <span className={styles.trFileName}>{f.name}</span>
              <span className={styles.trFileSize}>{fmtBytes(f.size)}</span>
              {f.size > 0 && (
                <div className={styles.trFileBar}>
                  <div className={styles.trFileBarFill} style={{ width: `${Math.round(f.done / f.size * 100)}%` }} />
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// ── Torrent download card ─────────────────────────────────────────────────────

function TorrentCard({ d, idx = 0, onDelete, onRetry }) {
  const isActive   = d.status === 'downloading' || d.status === 'metadata'
  const isDone     = d.status === 'done'
  const isError    = d.status === 'error'
  const isMetadata = d.status === 'metadata'
  const [expanded, setExpanded] = useState(false)
  useEffect(() => { if (isActive) setExpanded(true) }, [isActive])

  return (
    <div className={`${styles.card} ${styles.trCard} ${isActive ? styles.trCardActive : ''}`} style={{ '--i': idx }}>
      <div className={styles.cardTop}>
        <div className={`${styles.cardIcon} ${styles.trIcon}`}>
          {isDone    ? <DoneIcon />    :
           isError   ? <ErrorIcon />   :
           isActive  ? <SpinnerIcon /> :
                       <QueueIcon />}
        </div>
        <div className={styles.cardInfo}>
          <div className={styles.trTitleRow}>
            <span className={styles.filename} title={d.title}>{d.title}</span>
            <span className={styles.trBadge}>Torrent</span>
          </div>
          <span className={styles.urlRow}>
            <span className={styles.url}>{d.url.startsWith('magnet:') ? d.url.slice(0, 60) + '…' : d.url}</span>
            <CopyLinkButton url={d.url} />
          </span>
        </div>
        <span className={`${styles.badge} ${styles['badge_' + (isMetadata ? 'fetching' : d.status)]}`}>
          {isMetadata ? 'metadata' : d.status}
        </span>
        {isError && (
          <button className={styles.retryBtn} onClick={() => onRetry(d.id)} title="Retry">
            <RetryIcon />
          </button>
        )}
        {d.files?.length > 0 && (
          <button className={styles.expandBtn} onClick={() => setExpanded(e => !e)} title={expanded ? 'Collapse' : 'Files'}>
            <ChevronIcon open={expanded} />
          </button>
        )}
        <button
          className={`${styles.deleteBtn} ${isActive ? styles.deleteBtnCancel : ''}`}
          onClick={() => onDelete(d.id)}
          title={isActive ? 'Cancel' : 'Remove'}
        >
          <TrashIcon />
        </button>
      </div>

      {(isActive || isDone || d.progress > 0) && (
        <div className={styles.progressWrap}>
          <div className={styles.progressTrack}>
            <div
              className={`${styles.progressFill} ${isDone ? styles.progressDone : styles.progressTorrent}`}
              style={{ width: `${d.progress}%` }}
            />
          </div>
          <span className={styles.percent}>{d.progress}%</span>
        </div>
      )}

      <div className={styles.cardMeta}>
        {(isActive || isDone) && d.size_total > 0 && (
          <MetaChip>{fmtBytes(d.size_done)} / {fmtBytes(d.size_total)}</MetaChip>
        )}
        {isActive && d.speed_bps > 0 && <MetaChip accent>↓ {fmtBytes(d.speed_bps)}/s</MetaChip>}
        {isActive && d.upload_speed_bps > 0 && <MetaChip>↑ {fmtBytes(d.upload_speed_bps)}/s</MetaChip>}
        {isActive && d.seeds > 0 && <MetaChip>{d.seeds} seeds · {d.peers} peers</MetaChip>}
        {isActive && d.eta_seconds > 0 && <MetaChip>{fmtEta(d.eta_seconds)} left</MetaChip>}
        {isDone && d.completed_at && <MetaChip>Completed {fmtRelative(d.completed_at)}</MetaChip>}
        {isMetadata && <MetaChip>Fetching metadata…</MetaChip>}
        {isError && <span className={styles.errMsg}>{d.error}</span>}
        <MetaChip muted>Added {fmtRelative(d.added_at)}</MetaChip>
      </div>

      {expanded && d.files?.length > 0 && (
        <div className={styles.trFiles}>
          {d.files.map((f, i) => (
            <div key={i} className={styles.trFile}>
              <span className={styles.trFileName}>{f.name}</span>
              <span className={styles.trFileSize}>{fmtBytes(f.size)}</span>
              {f.size > 0 && (
                <div className={styles.trFileBar}>
                  <div className={styles.trFileBarFill} style={{ width: `${Math.round(f.done / f.size * 100)}%` }} />
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// ── shared components ─────────────────────────────────────────────────────────

function Stat({ label, value, color }) {
  return (
    <div className={`${styles.stat} ${styles['stat_' + color]}`}>
      <span className={styles.statVal}>{value}</span>
      <span className={styles.statLabel}>{label}</span>
    </div>
  )
}

function MetaChip({ children, accent, muted }) {
  return (
    <span className={`${styles.chip} ${accent ? styles.chipAccent : ''} ${muted ? styles.chipMuted : ''}`}>
      {children}
    </span>
  )
}

// ── helpers ───────────────────────────────────────────────────────────────────

function fmtBytes(b) {
  if (!b) return '0 B'
  if (b < 1024) return `${b} B`
  if (b < 1024 ** 2) return `${(b / 1024).toFixed(1)} KB`
  if (b < 1024 ** 3) return `${(b / 1024 ** 2).toFixed(1)} MB`
  return `${(b / 1024 ** 3).toFixed(2)} GB`
}
function fmtEta(s) {
  if (!s || s <= 0) return ''
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60), sec = s % 60
  return sec > 0 ? `${m}m ${sec}s` : `${m}m`
}
function fmtRelative(iso) {
  if (!iso) return ''
  const diff = Math.floor((Date.now() - new Date(iso).getTime()) / 1000)
  if (diff < 60) return 'just now'
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`
  return `${Math.floor(diff / 86400)}d ago`
}

// ── icons ─────────────────────────────────────────────────────────────────────

function DownloadIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
      <polyline points="7 10 12 15 17 10"/>
      <line x1="12" y1="15" x2="12" y2="3"/>
    </svg>
  )
}
function DoneIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="#4ade80" strokeWidth="2.5" strokeLinecap="round">
      <polyline points="20 6 9 17 4 12"/>
    </svg>
  )
}
function ErrorIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="#f87171" strokeWidth="2.5" strokeLinecap="round">
      <circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>
    </svg>
  )
}
function SpinnerIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" className="spin">
      <path d="M21 12a9 9 0 1 1-6.219-8.56"/>
    </svg>
  )
}
function QueueIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/>
      <line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/>
      <line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>
    </svg>
  )
}
function TrashIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="3 6 5 6 21 6"/>
      <path d="M19 6l-1 14H6L5 6"/>
      <path d="M10 11v6M14 11v6"/>
      <path d="M9 6V4h6v2"/>
    </svg>
  )
}
function ChevronIcon({ open }) {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"
      style={{ transform: open ? 'rotate(180deg)' : 'none', transition: 'transform 0.2s' }}>
      <polyline points="6 9 12 15 18 9"/>
    </svg>
  )
}
function PlayIcon({ size = 16 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor">
      <polygon points="5 3 19 12 5 21 5 3"/>
    </svg>
  )
}
function RetryIcon({ size = 14 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="1 4 1 10 7 10"/>
      <path d="M3.51 15a9 9 0 1 0 .49-4.95"/>
    </svg>
  )
}

function UploadFileIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
      <polyline points="17 8 12 3 7 8"/>
      <line x1="12" y1="3" x2="12" y2="15"/>
    </svg>
  )
}

function RenumberIcon({ size = 14 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
      <line x1="10" y1="6" x2="21" y2="6"/>
      <line x1="10" y1="12" x2="21" y2="12"/>
      <line x1="10" y1="18" x2="21" y2="18"/>
      <polyline points="3 6 4 5 4 9"/>
      <path d="M3 14h2a1 1 0 0 1 0 2H3l2 3H3"/>
    </svg>
  )
}

function LinkIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>
      <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>
    </svg>
  )
}

function CopyLinkButton({ url }) {
  const [copied, setCopied] = useState(false)
  const copy = (e) => {
    e.stopPropagation()
    navigator.clipboard?.writeText(url).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    })
  }
  return (
    <button className={styles.copyLinkBtn} onClick={copy} title={copied ? 'Copied!' : 'Copy link'}>
      {copied
        ? <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="#4ade80" strokeWidth="2.5" strokeLinecap="round"><polyline points="20 6 9 17 4 12"/></svg>
        : <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
      }
    </button>
  )
}
