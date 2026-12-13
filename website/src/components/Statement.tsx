import { motion, useReducedMotion, useScroll, useTransform } from 'framer-motion'
import type { MotionValue } from 'framer-motion'
import { useRef } from 'react'

function Word({ children, progress, range }: { children: string; progress: MotionValue<number>; range: [number, number] }) {
  const opacity = useTransform(progress, range, [0.16, 1])
  return (
    <motion.span style={{ opacity }} className="inline-block">
      {children}
    </motion.span>
  )
}

const lineOne = ['More', 'than', 'billing.']
const lineTwo = ['A', 'smarter', 'way', 'to', 'grow.']

export function Statement() {
  const ref = useRef<HTMLDivElement>(null)
  const reduce = useReducedMotion()
  const { scrollYProgress } = useScroll({ target: ref, offset: ['start 0.85', 'end 0.55'] })
  const all = [...lineOne, ...lineTwo]
  const total = all.length

  const renderWords = (words: string[], offset: number) =>
    words.map((word, index) => {
      const start = ((offset + index) / total) * 0.78
      const range: [number, number] = [start, start + 0.22]
      return reduce ? (
        <span key={`${word}-${index}`} className="inline-block">
          {word}&nbsp;
        </span>
      ) : (
        <span key={`${word}-${index}`} className="inline-block">
          <Word progress={scrollYProgress} range={range}>
            {word}
          </Word>
          &nbsp;
        </span>
      )
    })

  return (
    <section className="py-24 sm:py-36 lg:py-44">
      <div className="wrap" ref={ref}>
        <h2 className="display text-[clamp(3rem,9vw,8.4rem)] text-ink">
          <span className="block">{renderWords(lineOne, 0)}</span>
          <span className="block">{renderWords(lineTwo, lineOne.length)}</span>
        </h2>
        <div className="mt-12 grid gap-6 border-t border-line pt-8 sm:mt-16 lg:grid-cols-12">
          <p className="max-w-[30rem] text-[17px] leading-relaxed text-muted sm:text-[19px] lg:col-span-5 lg:col-start-8">
            Mediverese connects the counter, the stockroom and the supplier desk, so every sale, purchase and batch lands
            exactly where it should.
          </p>
        </div>
      </div>
    </section>
  )
}
