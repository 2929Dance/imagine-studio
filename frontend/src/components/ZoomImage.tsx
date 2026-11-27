import { useEffect, useRef, useState } from 'react'

interface View { scale: number; x: number; y: number }
const FIT: View = { scale: 1, x: 0, y: 0 }

/** An image that zooms with the mouse wheel (around the cursor), pans by dragging and resets on double click. */
export function ZoomImage({ src, alt }: { src: string; alt: string }) {
  const box = useRef<HTMLDivElement>(null)
  const [v, setV] = useState<View>(FIT)
  const drag = useRef<{ x: number; y: number } | null>(null)

  useEffect(() => {
    const el = box.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      const r = el.getBoundingClientRect()
      const px = e.clientX - r.left - r.width / 2
      const py = e.clientY - r.top - r.height / 2
      setV((o) => {
        const scale = Math.min(16, Math.max(1, o.scale * Math.exp(-e.deltaY * 0.0015)))
        if (scale === 1) return FIT
        const k = scale / o.scale
        return { scale, x: px - (px - o.x) * k, y: py - (py - o.y) * k }
      })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [])

  return (
    <div ref={box} className={`zoom ${v.scale > 1 ? 'zoomed' : ''}`}
      onDoubleClick={() => setV(FIT)}
      onPointerDown={(e) => {
        if (v.scale === 1) return
        e.currentTarget.setPointerCapture(e.pointerId)
        drag.current = { x: e.clientX - v.x, y: e.clientY - v.y }
      }}
      onPointerMove={(e) => {
        const d = drag.current
        if (d) setV((o) => ({ ...o, x: e.clientX - d.x, y: e.clientY - d.y }))
      }}
      onPointerUp={() => { drag.current = null }}>
      <img src={src} alt={alt} draggable={false}
        style={{ transform: `translate(${v.x}px, ${v.y}px) scale(${v.scale})` }} />
    </div>
  )
}
