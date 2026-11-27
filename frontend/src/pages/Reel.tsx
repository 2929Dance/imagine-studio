import { useCallback, useEffect, useRef, useState } from 'react'
import { api, fileUrl, thumbUrl } from '../lib/api'
import type { Asset } from '../lib/api'
import { refmodLabel } from '../lib/presets'

const BATCH = 20

function Clip({ a, active, near, muted, onOpen, onTag }: { a: Asset; active: boolean; near: boolean; muted: boolean; onOpen: () => void; onTag: (t: string) => void }) {
  const ref = useRef<HTMLVideoElement>(null)
  const [rating, setRating] = useState<-1 | 0 | 1>(a.rating ?? 0)
  const rate = (r: -1 | 1) => {
    const next = rating === r ? 0 : r
    setRating(next)
    api.rate(a.id, next).catch(() => setRating(rating))
  }
  const [showInfo, setShowInfo] = useState(false)
  useEffect(() => {
    const v = ref.current
    if (!v) return
    if (active) {
      v.currentTime = 0
      v.play().catch(() => {})
    } else {
      v.pause()
      setShowInfo(false)
    }
  }, [active])
  return (
    <section className="reel-item" data-id={a.id}>
      <video ref={ref} src={near ? fileUrl(a.id) : undefined} poster={thumbUrl(a.id)} loop playsInline muted={muted}
        preload={near ? 'auto' : 'none'} onClick={() => setShowInfo((s) => !s)} />
      <div className="reel-rate">
        <button type="button" className={rating === 1 ? 'on' : ''} title="Like" onClick={() => rate(1)}>👍</button>
        <button type="button" className={rating === -1 ? 'on' : ''} title="Dislike" onClick={() => rate(-1)}>👎</button>
      </div>
      <div className={`reel-caption${showInfo ? ' shown' : ''}`}>
        <div className="reel-text">
          <a className="reel-prompt" href={`#/a/${a.id}`} onClick={(e) => { e.preventDefault(); onOpen() }}>{a.user_prompt}</a>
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
  const [clips, setClips] = useState<Asset[]>([])
  const [active, setActive] = useState(0)
  const [muted, setMuted] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const [{ rating, tag, character }, setFilter] = useState<{ rating?: number; tag?: string; character?: string }>(() => {
    const q = new URLSearchParams(window.location.hash.split('?')[1])
    const r = q.get('rating')
    return { rating: r === null ? undefined : Number(r), tag: q.get('tag') ?? undefined, character: q.get('character') ?? undefined }
  })
  const current = useRef({ rating, tag, character })
  current.current = { rating, tag, character }

  const more = useCallback(() => {
    const asked = { rating, tag, character }
    return api.reel(BATCH, rating, tag, character).then((c) => {
      const now = current.current
      if (now.rating === asked.rating && now.tag === asked.tag && now.character === asked.character) setClips((p) => [...p, ...c])
    }).catch(() => {}).finally(() => setLoaded(true))
  }, [rating, tag, character])
  useEffect(() => { more() }, [more])

  const jumpToTag = (t: string) => {
    setClips([])
    setActive(0)
    setLoaded(false)
    setFilter({ tag: t })
  }

  // switch as soon as a clip is more than half in view instead of waiting for the momentum scroll to settle
  useEffect(() => {
    const el = box.current
    if (!el) return
    const onScroll = () => setActive(Math.max(0, Math.min(el.children.length - 1, Math.round(el.scrollTop / el.clientHeight))))
    el.addEventListener('scroll', onScroll, { passive: true })
    return () => el.removeEventListener('scroll', onScroll)
  }, [])

  useEffect(() => { if (clips.length && active >= clips.length - 3) more() }, [active, clips.length, more])

  // Short eased scroll to a clip; the browser's own smooth scrolling is too slow for quick browsing.
  const anim = useRef({ raf: 0, target: 0 })
  const goTo = useCallback((index: number) => {
    const el = box.current
    if (!el) return
    const last = Math.max(0, el.children.length - 1)
    const target = Math.min(last, Math.max(0, index))
    const from = el.scrollTop
    const to = target * el.clientHeight
    cancelAnimationFrame(anim.current.raf)
    anim.current.target = target
    if (from === to) return
    const start = performance.now()
    const dur = 220
    el.style.scrollSnapType = 'none'
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / dur)
      el.scrollTop = from + (to - from) * (1 - Math.pow(1 - t, 3))
      if (t < 1) anim.current.raf = requestAnimationFrame(step)
      else { el.style.scrollSnapType = ''; anim.current.raf = 0 }
    }
    anim.current.raf = requestAnimationFrame(step)
  }, [])
  const activeRef = useRef(active)
  activeRef.current = active
  const step = useCallback((d: number) => goTo((anim.current.raf ? anim.current.target : activeRef.current) + d), [goTo])

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      else if (e.key === 'ArrowDown' || e.key === 'j') step(1)
      else if (e.key === 'ArrowUp' || e.key === 'k') step(-1)
      else if (e.key === 'm') setMuted((m) => !m)
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [onClose, step])

  // one wheel gesture = one clip; trackpad inertia is ignored until it dies down
  useEffect(() => {
    const el = box.current
    if (!el) return
    let lock = 0
    let lastWheel = 0
    const wheel = (e: WheelEvent) => {
      if (e.ctrlKey || Math.abs(e.deltaY) < Math.abs(e.deltaX)) return
      e.preventDefault()
      const now = performance.now()
      const idle = now - lastWheel > 100
      lastWheel = now
      if (!idle || now < lock || Math.abs(e.deltaY) < 4) return
      lock = now + 240
      step(e.deltaY > 0 ? 1 : -1)
    }
    el.addEventListener('wheel', wheel, { passive: false })
    return () => el.removeEventListener('wheel', wheel)
  }, [step, clips.length > 0])

  return (
    <div className="reel">
      <div className="reel-bar">
        <button type="button" className="ghost" onClick={onClose}>← Back</button>
        {(tag || character) && (
          <button type="button" className="ghost" title="Show all videos"
            onClick={() => { setClips([]); setActive(0); setLoaded(false); setFilter({}) }}>{tag ? `#${tag}` : refmodLabel(character ?? '')} ✕</button>
        )}
        <button type="button" className="ghost" onClick={() => setMuted(!muted)}>{muted ? '🔇 Muted' : '🔊 Sound'}</button>
      </div>
      <div className="reel-scroll" ref={box}>
        {clips.map((a, i) => (
          <Clip key={`${a.id}-${i}`} a={a} active={i === active} near={Math.abs(i - active) <= 1} muted={muted} onOpen={() => onOpen(a.id)} onTag={jumpToTag} />
        ))}
      </div>
      {clips.length > 0 && (
        <div className="reel-strip">
          {clips.slice(Math.max(0, active - 2), active + 3).map((a, k) => {
            const i = Math.max(0, active - 2) + k
            return (
              <button key={`${a.id}-${i}`} type="button" className={i === active ? 'cur' : i < active ? 'seen' : ''}
                onClick={() => goTo(i)}>
                <img src={thumbUrl(a.id)} alt="" />
              </button>
            )
          })}
        </div>
      )}
      {loaded && !clips.length && <p className="hint empty">No videos yet.</p>}
    </div>
  )
}
