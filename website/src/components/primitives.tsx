import { motion, useReducedMotion, useScroll, useTransform } from 'framer-motion'
import { useId, useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'

/* ------------------------------------------------------------------ */
/* Brand                                                               */
/* ------------------------------------------------------------------ */

export function LogoMark({ size = 32 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <rect width="32" height="32" rx="9" fill="#174B3B" />
      <path d="M9 22V11.5L16 18l7-6.5V22" stroke="#FAFAF8" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="24" cy="8" r="2" fill="#A7B8A8" />
    </svg>
  )
}

export function Logo({ dark = false }: { dark?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <LogoMark size={30} />
      <span className={`text-[15px] font-bold tracking-[0.22em] ${dark ? 'text-ivory' : 'text-ink'}`}>MEDIVERSE</span>
    </span>
  )
}

/* ------------------------------------------------------------------ */
/* Buttons                                                             */
/* ------------------------------------------------------------------ */

type BtnVariant = 'solid' | 'outline' | 'light' | 'outlineLight'

const btnBase =
  'inline-flex items-center justify-center gap-2 rounded-full px-6 py-3.5 text-[15px] font-semibold transition duration-300 ease-premium active:scale-[0.98]'

const btnVariants: Record<BtnVariant, string> = {
  solid: 'bg-forest text-ivory hover:bg-deep shadow-[0_10px_24px_-10px_rgba(23,75,59,0.7)]',
  outline: 'border border-ink/15 text-ink hover:border-forest hover:text-forest',
  light: 'bg-ivory text-deep hover:bg-white',
  outlineLight: 'border border-ivory/25 text-ivory hover:border-ivory/70',
}

export function Btn({
  variant = 'solid',
  href,
  onClick,
  children,
  className = '',
}: {
  variant?: BtnVariant
  href?: string
  onClick?: () => void
  children: ReactNode
  className?: string
}) {
  const cls = `${btnBase} ${btnVariants[variant]} ${className}`
  if (href) {
    return (
      <a href={href} className={cls}>
        {children}
      </a>
    )
  }
  return (
    <button type="button" onClick={onClick} className={cls}>
      {children}
    </button>
  )
}

/* ------------------------------------------------------------------ */
/* Scaled stage: lays a mockup out at a fixed design size, then scales */
/* it to fit its container so nothing ever overflows or reflows.       */
/* ------------------------------------------------------------------ */

export function ScaledStage({
  width,
  height,
  minScale = 0.5,
  maxScale = 1.2,
  className = '',
  children,
}: {
  width: number
  height: number
  minScale?: number
  maxScale?: number
  className?: string
  children: ReactNode
}) {
  const outer = useRef<HTMLDivElement>(null)
  const [box, setBox] = useState<{ scale: number; cropped: boolean } | null>(null)

  useLayoutEffect(() => {
    const el = outer.current
    if (!el) return
    const update = () => {
      const available = el.clientWidth
      const scale = Math.min(maxScale, Math.max(minScale, available / width))
      setBox({ scale, cropped: width * scale > available + 1 })
    }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(el)
    return () => observer.disconnect()
  }, [width, minScale, maxScale])

  const scale = box?.scale ?? 1
  const cropped = box?.cropped ?? false

  return (
    <div
      ref={outer}
      className={`relative w-full ${className}`}
      style={{
        height: height * scale,
        overflow: cropped ? 'hidden' : 'visible',
        WebkitMaskImage: cropped ? 'linear-gradient(to right, #000 82%, transparent 100%)' : undefined,
        maskImage: cropped ? 'linear-gradient(to right, #000 82%, transparent 100%)' : undefined,
      }}
    >
      <div
        style={{
          width: width * scale,
          height: height * scale,
          marginInline: 'auto',
          visibility: box ? 'visible' : 'hidden',
        }}
      >
        <div style={{ width, height, transform: `scale(${scale})`, transformOrigin: 'top left' }}>{children}</div>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* Motion & editorial helpers                                          */
/* ------------------------------------------------------------------ */

export function Eyebrow({
  children,
  dark = false,
  className = '',
}: {
  children: ReactNode
  dark?: boolean
  className?: string
}) {
  return (
    <div
      className={`inline-flex items-center gap-2 text-[11.5px] font-semibold uppercase tracking-[0.2em] ${
        dark ? 'text-sage' : 'text-forest/80'
      } ${className}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${dark ? 'bg-sage' : 'bg-forest'}`} />
      <span>{children}</span>
    </div>
  )
}

export function Reveal({
  children,
  delay = 0,
  y = 24,
  className = '',
}: {
  children: ReactNode
  delay?: number
  y?: number
  className?: string
}) {
  const reduce = useReducedMotion()
  return (
    <motion.div
      className={className}
      initial={reduce ? false : { opacity: 0, y }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.16 }}
      transition={{ duration: 0.75, delay, ease: [0.22, 1, 0.36, 1] }}
    >
      {children}
    </motion.div>
  )
}

export function Parallax({
  children,
  distance = 26,
  className = '',
}: {
  children: ReactNode
  distance?: number
  className?: string
}) {
  const ref = useRef<HTMLDivElement>(null)
  const reduce = useReducedMotion()
  const { scrollYProgress } = useScroll({ target: ref, offset: ['start end', 'end start'] })
  const y = useTransform(scrollYProgress, [0, 1], [distance, -distance])
  return (
    <motion.div ref={ref} style={reduce ? undefined : { y }} className={className}>
      {children}
    </motion.div>
  )
}

/* ------------------------------------------------------------------ */
/* Tiny chart primitives (pure SVG / CSS, no chart library)            */
/* ------------------------------------------------------------------ */

export function Bars({
  values,
  height,
  barClass = 'bg-forest',
  mutedClass = 'bg-sage/50',
  highlight = -1,
  gap = 6,
  delay = 0,
}: {
  values: number[]
  height: number
  barClass?: string
  mutedClass?: string
  highlight?: number
  gap?: number
  delay?: number
}) {
  const max = Math.max(...values, 1)
  return (
    <div className="flex w-full items-end" style={{ height, gap }}>
      {values.map((value, index) => (
        <motion.div
          key={index}
          className={`flex-1 rounded-[3px] ${highlight < 0 || index === highlight ? barClass : mutedClass}`}
          style={{ height: `${(value / max) * 100}%`, transformOrigin: 'bottom' }}
          initial={{ scaleY: 0 }}
          whileInView={{ scaleY: 1 }}
          viewport={{ once: true, amount: 0.2 }}
          transition={{ duration: 0.7, delay: delay + index * 0.05, ease: [0.22, 1, 0.36, 1] }}
        />
      ))}
    </div>
  )
}

function smoothPath(points: Array<[number, number]>): string {
  if (points.length === 0) return ''
  let d = `M ${points[0][0]} ${points[0][1]}`
  for (let i = 1; i < points.length; i += 1) {
    const [x0, y0] = points[i - 1]
    const [x1, y1] = points[i]
    const mid = (x0 + x1) / 2
    d += ` C ${mid} ${y0}, ${mid} ${y1}, ${x1} ${y1}`
  }
  return d
}

export function AreaLine({
  values,
  width,
  height,
  stroke = '#174B3B',
  fillFrom = 'rgba(23,75,59,0.22)',
  secondary,
  secondaryStroke = '#A7B8A8',
  delay = 0,
}: {
  values: number[]
  width: number
  height: number
  stroke?: string
  fillFrom?: string
  secondary?: number[]
  secondaryStroke?: string
  delay?: number
}) {
  const gradientId = `area-${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  const all = secondary ? [...values, ...secondary] : values
  const max = Math.max(...all, 1)
  const pad = 6
  const toPoints = (series: number[]): Array<[number, number]> =>
    series.map((value, index) => [
      (index / Math.max(series.length - 1, 1)) * width,
      pad + (1 - value / max) * (height - pad * 2),
    ])
  const main = toPoints(values)
  const mainPath = smoothPath(main)
  const areaPath = `${mainPath} L ${width} ${height} L 0 ${height} Z`
  const secondPath = secondary ? smoothPath(toPoints(secondary)) : ''

  return (
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" height="100%" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
      <defs>
        <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={fillFrom} />
          <stop offset="100%" stopColor="rgba(23,75,59,0)" />
        </linearGradient>
      </defs>
      {[0.25, 0.5, 0.75].map((fraction) => (
        <line
          key={fraction}
          x1="0"
          x2={width}
          y1={height * fraction}
          y2={height * fraction}
          stroke="#E4E6DF"
          strokeWidth="1"
          strokeDasharray="3 5"
        />
      ))}
      <motion.path
        d={areaPath}
        fill={`url(#${gradientId})`}
        initial={{ opacity: 0 }}
        whileInView={{ opacity: 1 }}
        viewport={{ once: true, amount: 0.3 }}
        transition={{ duration: 1, delay: delay + 0.4 }}
      />
      {secondPath ? (
        <motion.path
          d={secondPath}
          fill="none"
          stroke={secondaryStroke}
          strokeWidth="2"
          strokeLinecap="round"
          strokeDasharray="1 0"
          initial={{ pathLength: 0 }}
          whileInView={{ pathLength: 1 }}
          viewport={{ once: true, amount: 0.3 }}
          transition={{ duration: 1.3, delay, ease: [0.22, 1, 0.36, 1] }}
        />
      ) : null}
      <motion.path
        d={mainPath}
        fill="none"
        stroke={stroke}
        strokeWidth="2.5"
        strokeLinecap="round"
        initial={{ pathLength: 0 }}
        whileInView={{ pathLength: 1 }}
        viewport={{ once: true, amount: 0.3 }}
        transition={{ duration: 1.3, delay, ease: [0.22, 1, 0.36, 1] }}
      />
    </svg>
  )
}
