import { motion, useReducedMotion, useScroll, useTransform } from 'framer-motion'
import { useRef } from 'react'
import { WINDOWS_DOWNLOAD_URL } from '../config'
import { useDialog } from '../dialog'
import { DashboardMock } from './mockups'
import { Btn, Logo, ScaledStage } from './primitives'

const ease = [0.22, 1, 0.36, 1] as const

function Line({ children, delay }: { children: string; delay: number }) {
  const reduce = useReducedMotion()
  return (
    <span className="-mb-[0.14em] block overflow-hidden pb-[0.14em]">
      <motion.span
        className="block"
        initial={reduce ? false : { y: '105%' }}
        animate={{ y: 0 }}
        transition={{ duration: 1, delay, ease }}
      >
        {children}
      </motion.span>
    </span>
  )
}

export function Hero() {
  const { open } = useDialog()
  const reduce = useReducedMotion()
  const stageRef = useRef<HTMLDivElement>(null)
  const { scrollYProgress } = useScroll({ target: stageRef, offset: ['start 0.95', 'start 0.25'] })
  const rotateX = useTransform(scrollYProgress, [0, 1], [9, 0])

  return (
    <section id="home" className="relative overflow-hidden pb-16 pt-32 sm:pb-24 sm:pt-40 lg:pt-44">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-[720px] bg-[radial-gradient(60%_55%_at_50%_0%,rgba(167,184,168,0.30),rgba(250,250,248,0)_70%)]"
      />
      <div className="wrap relative text-center">
        <div className="mb-5 inline-flex">
          <Logo />
        </div>
        <h1 className="display mx-auto max-w-[16ch] text-[clamp(3.1rem,8.6vw,7.4rem)] text-ink sm:max-w-none">
          <Line delay={0.1}>Your pharmacy deserves</Line>
          <Line delay={0.22}>a smarter universe.</Line>
        </h1>

        <motion.p
          className="mx-auto mt-7 max-w-[34rem] text-[17px] leading-relaxed text-muted sm:text-[19px]"
          initial={reduce ? false : { opacity: 0, y: 14 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.9, delay: 0.7, ease }}
        >
          One intelligent platform to manage billing, inventory, purchasing and your entire pharmacy business, beautifully
          connected.
        </motion.p>

        <motion.div
          className="mt-9 flex flex-col items-center justify-center gap-3 sm:flex-row"
          initial={reduce ? false : { opacity: 0, y: 14 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.9, delay: 0.85, ease }}
        >
          <Btn href={WINDOWS_DOWNLOAD_URL ?? '#platform'} className="w-full sm:w-auto">
            {WINDOWS_DOWNLOAD_URL ? 'Download for Windows' : 'Explore Mediverese'}
          </Btn>
          <Btn variant="outline" onClick={() => open('demo')} className="w-full sm:w-auto">
            Get a Demo
          </Btn>
        </motion.div>
      </div>

      <motion.div
        ref={stageRef}
        className="wrap relative mt-14 sm:mt-20"
        initial={reduce ? false : { opacity: 0, y: 70 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 1.3, delay: 1, ease }}
      >
        <motion.div style={reduce ? undefined : { rotateX, transformPerspective: 1800, transformOrigin: 'center top' }}>
          <ScaledStage width={1120} height={660} minScale={0.5} maxScale={1.3}>
            <DashboardMock variant="hero" />
          </ScaledStage>
        </motion.div>
      </motion.div>
    </section>
  )
}
