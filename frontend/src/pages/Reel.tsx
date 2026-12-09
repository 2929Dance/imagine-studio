import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ArrowLeft, ExternalLink, SkipForward, ThumbsDown, ThumbsUp, Volume2, VolumeX, X } from 'lucide-react'
import { api, fileUrl, thumbUrl } from '../lib/api'
import type { Asset } from '../lib/api'
import { refmodLabel } from '../lib/presets'
import { useI18n } from '../i18n/I18nProvider'

const BATCH = 20

type ReelJump = { to: number; skip: number }
/** Clips kept mounted around the current one. The rest stay as empty snap slots. */
const MOUNT_WINDOW = 2

function releaseVideo(v: HTMLVideoElement) {
  v.pause()
  v.removeAttribute('src')
  v.load()
}

function Clip({ a, active, near, muted, autoplay, onToggleAutoplay, onToggleMute, onToggleControls, onEnded, onOpen, onTag }: {
  a: Asset; active: boolean; near: boolean; muted: boolean; autoplay: boolean
  onToggleAutoplay: () => void; onToggleMute: () => void; onToggleControls: () => void
  onEnded: () => void; onOpen: () => void; onTag: (t: string) => void
}) {
  const { t } = useI18n()
  const ref = useRef<HTMLVideoElement>(null)
  const held = useRef(false)
  const [rating, setRating] = useState<-1 | 0 | 1>(a.rating ?? 0)
  const rate = (r: -1 | 1) => {
    const next = rating === r ? 0 : r
    setRating(next)
    api.rate(a.id, next).catch(() => setRating(rating))
  }
  const [showInfo, setShowInfo] = useState(false)
  const toggleInfo = () => { setShowInfo((s) => !s); onToggleControls() }
  const openAsset = (e: React.MouseEvent<HTMLAnchorElement>) => { e.preventDefault(); onOpen() }
  useEffect(() => {
    const v = ref.current
    if (!v) return
    if (!near) {
      if (!held.current) return
      held.current = false
      releaseVideo(v)
      return
    }
    held.current = true
    if (active) {
      v.currentTime = 0
      v.play().catch(() => {})
    } else {
      v.pause()
      setShowInfo(false)
    }
  }, [active, near])
  useEffect(() => () => {
    const v = ref.current
    if (v && held.current) releaseVideo(v)
  }, [])
  return (
    <section className="reel-item" data-id={a.id}>
      <video ref={ref} src={near ? fileUrl(a.id) : undefined} poster={thumbUrl(a.id)} loop={!autoplay} onEnded={onEnded} playsInline muted={muted}
        preload={near ? 'auto' : 'none'} role="button" tabIndex={0} aria-label={t('reelControls')}
        onClick={toggleInfo} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleInfo() } }} />
      <div className="reel-rate">
        <button type="button" className={rating === 1 ? 'on' : ''} title={t('like')} aria-label={t('like')} aria-pressed={rating === 1} onClick={() => rate(1)}><ThumbsUp aria-hidden="true" /></button>
        <button type="button" className={rating === -1 ? 'on' : ''} title={t('dislike')} aria-label={t('dislike')} aria-pressed={rating === -1} onClick={() => rate(-1)}><ThumbsDown aria-hidden="true" /></button>
        <button type="button" className={autoplay ? 'on' : ''} title={t(autoplay ? 'autoplayOn' : 'autoplayOff')}
          aria-label={t('autoplay')} aria-pressed={autoplay} onClick={onToggleAutoplay}><SkipForward aria-hidden="true" /></button>
        <button type="button" title={t(muted ? 'unmuteKey' : 'muteKey')} aria-label={t(muted ? 'unmute' : 'mute')} aria-pressed={muted} onClick={onToggleMute}>{muted ? <VolumeX aria-hidden="true" /> : <Volume2 aria-hidden="true" />}</button>
      </div>
      <div className={`reel-caption${showInfo ? ' shown' : ''}`}>
        <div className="reel-text">
          <div className="reel-prompt-row">
            <a className="reel-prompt" href={`#/a/${a.id}`} onClick={openAsset}>{a.user_prompt}</a>
            <a className="reel-open" href={`#/a/${a.id}`} onClick={openAsset} title={t('openVideo')} aria-label={t('openVideo')}>
              <ExternalLink aria-hidden="true" />
            </a>
          </div>
          {!!a.tags?.length && (
            <div className="reel-tags">
              {a.tags.map((t) => <button key={t} type="button" className="chip" onClick={() => onTag(t)}>#{t}</button>)}
            </div>
          )}
        </div>
      </div>
    </section>
  )
}

/** Full-screen vertical feed of random videos, one per screen. */
export function Reel({ onClose, onOpen }: { onClose: () => void; onOpen: (id: string) => void }) {
  const { t } = useI18n()
  const [clips, setClips] = useState<Asset[]>([])
  const [active, setActive] = useState(0)
  const activeIndex = useRef(0)
  const [controlsShown, setControlsShown] = useState(false)
  const [muted, setMuted] = useState(false)
  const [autoplay, setAutoplay] = useState(() => localStorage.getItem('reel-autoplay') === '1')
  const toggleAutoplay = () => setAutoplay((v) => { localStorage.setItem('reel-autoplay', v ? '0' : '1'); return !v })
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const seen = useRef(new Set<string>())
  const last = useRef<string | undefined>(undefined)
  const requestVersion = useRef(0)
  const inFlight = useRef(false)
  const [filterVersion, setFilterVersion] = useState(0)
  const [{ rating, tag, character }, setFilter] = useState<{ rating?: number; tag?: string; character?: string }>(() => {
    const q = new URLSearchParams(window.location.hash.split('?')[1])
    const r = q.get('rating')
    return { rating: r === null ? undefined : Number(r), tag: q.get('tag') ?? undefined, character: q.get('character') ?? undefined }
  })
  const activeFilters = [
    rating === undefined ? null : t(rating === 1 ? 'liked' : rating === -1 ? 'disliked' : 'unrated'),
    tag ? `#${tag}` : null,
    character ? refmodLabel(character) : null,
  ].filter((value): value is string => value !== null)
  const more = useCallback(async () => {
    if (inFlight.current) return
    const version = requestVersion.current
    inFlight.current = true
    try {
      let next = await api.reel(BATCH, rating, tag, character, [...seen.current])
      if (version !== requestVersion.current) return
      if (!next.length && seen.current.size) {
        next = await api.reel(BATCH, rating, tag, character, [], last.current)
        if (version !== requestVersion.current) return
        seen.current.clear()
      }
      setError(null)
      next.forEach((clip) => seen.current.add(clip.id))
      if (next.length) {
        last.current = next[next.length - 1].id
        setClips((previous) => [...previous, ...next])
      }
    } catch (e) {
      if (version === requestVersion.current) setError(e instanceof Error ? e.message : String(e))
    } finally {
      if (version === requestVersion.current) {
        inFlight.current = false
        setLoaded(true)
      }
    }
  }, [rating, tag, character])
  useEffect(() => { more() }, [more, filterVersion])

  const resetFilter = (filter: { rating?: number; tag?: string; character?: string }) => {
    requestVersion.current++
    inFlight.current = false
    seen.current.clear()
    last.current = undefined
    setClips([])
    setActive(0)
    activeIndex.current = 0
    setControlsShown(false)
    setLoaded(false)
    setError(null)
    setFilter(filter)
    setFilterVersion((v) => v + 1)
    jumpRef.current = null
    pinIndex.current = null
    setJump(null)
    if (box.current) {
      box.current.style.scrollSnapType = ''
      box.current.scrollTop = 0
    }
  }
  const jumpToTag = (t: string) => resetFilter({ tag: t })
  const jumpRef = useRef<ReelJump | null>(null)
  const pinIndex = useRef<number | null>(null)
  const snapRestore = useRef<string | null>(null)
  const [jump, setJump] = useState<ReelJump | null>(null)
  const jumpToClip = (i: number) => {
    const el = box.current
    if (!el || jumpRef.current) return
    const from = activeIndex.current
    if (Math.abs(i - from) <= 1) {
      el.children[i]?.scrollIntoView({ behavior: 'smooth' })
      return
    }
    const next = { to: i, skip: from + Math.sign(i - from) }
    jumpRef.current = next
    setJump(next)
  }
  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    if (!jump) {
      if (pinIndex.current == null) return
      const i = pinIndex.current
      pinIndex.current = null
      el.scrollTop = i * el.clientHeight
      if (snapRestore.current != null) {
        el.style.scrollSnapType = snapRestore.current
        snapRestore.current = null
      }
      return
    }
    const { to, skip } = jump
    snapRestore.current = el.style.scrollSnapType
    el.style.scrollSnapType = 'none'
    if (skip < activeIndex.current) {
      const current = el.children[activeIndex.current]
      if (current instanceof HTMLElement) el.scrollTop = current.offsetTop
    }
    let timer = 0
    let frame = 0
    const finish = () => {
      if (jumpRef.current?.to !== to) return
      const node = el.children[to]
      if (!(node instanceof HTMLElement) || Math.abs(el.scrollTop - node.offsetTop) > 1) {
        timer = window.setTimeout(finish, 90)
        return
      }
      jumpRef.current = null
      pinIndex.current = to
      activeIndex.current = to
      setActive(to)
      setControlsShown(false)
      setJump(null)
    }
    const onScroll = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(finish, 90)
    }
    frame = requestAnimationFrame(() => {
      const node = el.children[to]
      if (node instanceof HTMLElement) el.scrollTo({ top: node.offsetTop, behavior: 'smooth' })
      timer = window.setTimeout(finish, 700)
      el.addEventListener('scroll', onScroll, { passive: true })
      el.addEventListener('scrollend', finish)
    })
    return () => {
      cancelAnimationFrame(frame)
      window.clearTimeout(timer)
      el.removeEventListener('scroll', onScroll)
      el.removeEventListener('scrollend', finish)
      if (pinIndex.current == null && snapRestore.current != null) {
        el.style.scrollSnapType = snapRestore.current
        snapRestore.current = null
      }
    }
  }, [jump])

  // switch as soon as a clip is more than half in view instead of waiting for the momentum scroll to settle
  useEffect(() => {
    const el = box.current
    if (!el) return
    const onScroll = () => {
      if (jumpRef.current) return
      const next = Math.max(0, Math.min(el.children.length - 1, Math.round(el.scrollTop / el.clientHeight)))
      if (next !== activeIndex.current) {
        activeIndex.current = next
        setActive(next)
        setControlsShown(false)
      }
    }
    el.addEventListener('scroll', onScroll, { passive: true })
    return () => el.removeEventListener('scroll', onScroll)
  }, [])

  useEffect(() => { if (clips.length && active >= clips.length - 3) more() }, [active, clips.length, more])

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const el = box.current
      if (!el) return
      if (e.key === 'Escape') onClose()
      else if (e.key === 'ArrowDown' || e.key === 'j') el.scrollBy({ top: el.clientHeight, behavior: 'smooth' })
      else if (e.key === 'ArrowUp' || e.key === 'k') el.scrollBy({ top: -el.clientHeight, behavior: 'smooth' })
      else if (e.key === 'm') setMuted((m) => !m)
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [onClose])

  return (
    <div className={`reel ${clips.length ? 'has-clips' : ''} ${controlsShown ? 'controls-shown' : ''}`}>
      <div className="reel-bar">
        <button type="button" className="ghost" onClick={onClose}><ArrowLeft aria-hidden="true" /> {t('back')}</button>
        {activeFilters.length > 0 && (
          <button type="button" className="ghost" title={t('showAllVideos')} aria-label={t('showAllVideos')}
            onClick={() => resetFilter({})}>{activeFilters.join(' · ')} <X aria-hidden="true" /></button>
        )}
      </div>
      <div className="reel-scroll" ref={box}>
        {clips.map((a, i) => (
          i !== jump?.skip && Math.abs(i - active) <= MOUNT_WINDOW ? (
            <Clip key={`${a.id}-${i}`} a={a} active={i === active} near={Math.abs(i - active) <= 1 || i === jump?.to} muted={muted} autoplay={autoplay} onToggleAutoplay={toggleAutoplay} onToggleMute={() => setMuted((m) => !m)} onToggleControls={() => setControlsShown((v) => !v)}
              onEnded={() => {
                const el = box.current
                if (el && i < clips.length - 1) el.scrollBy({ top: el.clientHeight, behavior: 'smooth' })
                else el?.children[i]?.querySelector('video')?.play().catch(() => {})
              }} onOpen={() => onOpen(a.id)} onTag={jumpToTag} />
          ) : <div key={`${a.id}-${i}`} className={`reel-item${i === jump?.skip ? ' skipped' : ''}`} />
        ))}
      </div>
      {clips.length > 0 && (
        <div className="reel-strip">
          {clips.slice(Math.max(0, active - 2), active + 3).map((a, k) => {
            const i = Math.max(0, active - 2) + k
            return (
              <button key={`${a.id}-${i}`} type="button" className={i === active ? 'cur' : i < active ? 'seen' : ''}
                onClick={() => jumpToClip(i)}>
                <img src={thumbUrl(a.id)} alt="" />
                {a.params.duration ? <span className="reel-dur">{t('secondsShort', { count: a.params.duration })}</span> : null}
              </button>
            )
          })}
        </div>
      )}
      {error && <div className="reel-error" role="alert">{t('loadVideosError', { error })} <button type="button" onClick={more}>{t('retry')}</button></div>}
      {loaded && !clips.length && !error && <p className="hint empty">{t('noVideos')}</p>}
    </div>
  )
}
