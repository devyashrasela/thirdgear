import { useEffect, useRef } from 'react'
import { Button } from '../../components/Button.jsx'

const WIDTH = 600
const HEIGHT = 200
// Total stroke length, in canvas pixels, below which a drawing is only a stray tap.
const MINIMUM_INK = 80

// Draws with finger, pen or mouse. Black on white in either theme, so the saved
// image reads the same on screen and on paper.
export function SignaturePad({ onChange }) {
  const canvas = useRef(null)
  const stroke = useRef(null)
  const ink = useRef(0)

  function blank() {
    const context = canvas.current.getContext('2d')
    context.fillStyle = '#fff'
    context.fillRect(0, 0, WIDTH, HEIGHT)
    context.strokeStyle = '#111'
    context.lineWidth = 3
    context.lineCap = 'round'
    context.lineJoin = 'round'
    ink.current = 0
    stroke.current = null
  }

  useEffect(blank, [])

  function point(event) {
    const box = canvas.current.getBoundingClientRect()
    return {
      x: ((event.clientX - box.left) * WIDTH) / box.width,
      y: ((event.clientY - box.top) * HEIGHT) / box.height,
    }
  }

  function start(event) {
    // One finger at a time, so a resting palm does not draw a second line.
    if (stroke.current || event.button > 0) return
    event.currentTarget.setPointerCapture(event.pointerId)
    stroke.current = { id: event.pointerId, ...point(event) }
  }

  function move(event) {
    const from = stroke.current
    if (!from || from.id !== event.pointerId) return
    const to = point(event)
    const context = canvas.current.getContext('2d')
    context.beginPath()
    context.moveTo(from.x, from.y)
    context.lineTo(to.x, to.y)
    context.stroke()
    ink.current += Math.hypot(to.x - from.x, to.y - from.y)
    stroke.current = { id: from.id, ...to }
  }

  function end(event) {
    if (stroke.current?.id !== event.pointerId) return
    stroke.current = null
    if (ink.current >= MINIMUM_INK) onChange(canvas.current.toDataURL('image/png'))
  }

  return (
    <div className="signature-pad">
      <canvas
        ref={canvas}
        width={WIDTH}
        height={HEIGHT}
        role="img"
        aria-label="Signature box. Draw your signature with a finger or mouse."
        onPointerDown={start}
        onPointerMove={move}
        onPointerUp={end}
        onPointerCancel={end}
      />
      <Button onClick={() => { blank(); onChange('') }}>Clear</Button>
    </div>
  )
}
