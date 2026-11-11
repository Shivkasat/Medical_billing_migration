import { motion, useReducedMotion, useScroll, useTransform } from 'framer-motion'
import { ArrowRight, Mic, PackageCheck, ScanLine, Store } from 'lucide-react'
import { useRef, useState } from 'react'
import { useDialog } from '../dialog'
import { RealScreenWindow } from './RealScreens'
import type { ScreenKey } from './RealScreens'
import { Btn } from './primitives'

const ease = [0.22, 1, 0.36, 1] as const

const highlights = [
  { icon: Mic, label: 'Offline Voice & Barcode POS' },
  { icon: PackageCheck, label: 'Batch-wise FEFO Stock' },
  { icon: ScanLine, label: 'AI Purchase Bill Entry' },
  { icon: Store, label: 'Storefront & WhatsApp Bot' },
]

const heroTabs: Array<{ key: ScreenKey; label: string }> = [
  { key: 'Dashboard', label: 'Dashboard' },
  { key: 'VoiceBilling', label: 'Voice Billing' },
  { key: 'Billing', label: 'POS Cart' },
  { key: 'Inventory', label: 'Inventory' },
  { key: 'Purchases', label: 'AI Purchases' },
]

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
  const [heroScreen, setHeroScreen] = useState<ScreenKey>('Dashboard')
  const { scrollYProgress } = useScroll({ target: stageRef, offset: ['start 0.95', 'start 0.25'] })
  const rotateX = useTransform(scrollYProgress, [0, 1], [8, 0])

  return (
    <section id="home" className="relative overflow-hidden pb-16 pt-28 sm:pb-24 sm:pt-36 lg:pt-40">
      <div
        aria-hidden="true"
        className="bg-grid-ivory pointer-events-none absolute inset-x-0 top-0 h-[680px] [mask-image:radial-gradient(65%_65%_at_50%_20%,#000,transparent)]"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-[720px] bg-[radial-gradient(60%_55%_at_50%_0%,rgba(167,184,168,0.34),rgba(250,250,248,0)_70%)]"
      />

      <div className="wrap relative text-center">
        <motion.div
          className="mb-7 inline-flex items-center gap-2 rounded-full border border-forest/15 bg-white/80 px-4 py-1.5 text-[12.5px] font-medium text-forest shadow-soft backdrop-blur-sm"
          initial={reduce ? false : { opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.7, delay: 0.05, ease }}
        >
          <span className="pulse-dot h-2 w-2 rounded-full bg-forest" />
          Built for Indian pharmacies · GST, FEFO &amp; Voice Billing
        </motion.div>

        <h1 className="display mx-auto max-w-[16ch] text-[clamp(3.1rem,8.6vw,7.4rem)] text-ink sm:max-w-none">
          <Line delay={0.1}>Your pharmacy deserves</Line>
          <Line delay={0.22}>a smarter universe.</Line>
        </h1>

        <motion.p
          className="mx-auto mt-7 max-w-[36rem] text-[17px] leading-relaxed text-muted sm:text-[19px]"
          initial={reduce ? false : { opacity: 0, y: 14 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.9, delay: 0.65, ease }}
        >
          One intelligent platform to manage counter billing, batch-wise inventory, AI purchasing and your entire
          pharmacy business, beautifully connected.
        </motion.p>

        <motion.div
          className="mt-9 flex flex-col items-center justify-center gap-3 sm:flex-row"
          initial={reduce ? false : { opacity: 0, y: 14 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.9, delay: 0.8, ease }}
        >
          <Btn href="#platform" className="w-full sm:w-auto">
            Explore Mediverse <ArrowRight size={16} />
          </Btn>
          <Btn variant="outline" onClick={() => open('demo')} className="w-full sm:w-auto">
            Get a Demo
          </Btn>
        </motion.div>

        <motion.ul
          className="mx-auto mt-10 flex max-w-[54rem] flex-wrap items-center justify-center gap-2.5 sm:gap-3"
          initial={reduce ? false : { opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.9, delay: 0.92, ease }}
        >
          {highlights.map((item) => {
            const Icon = item.icon
            return (
              <li
                key={item.label}
                className="inline-flex items-center gap-2 rounded-full border border-line bg-white/70 px-3.5 py-1.5 text-[12.5px] font-medium text-ink/80"
              >
                <Icon size={14} className="text-forest" />
                {item.label}
              </li>
            )
          })}
        </motion.ul>
      </div>

      <motion.div
        ref={stageRef}
        className="wrap relative mt-12 sm:mt-16"
        initial={reduce ? false : { opacity: 0, y: 70 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 1.25, delay: 0.95, ease }}
      >
        <div className="mb-3 flex flex-wrap items-center justify-center gap-2 text-[12px] font-medium text-muted">
          <span className="h-1.5 w-1.5 rounded-full bg-forest" />
          Actual app screens — switch tabs or click any screenshot to view full size
        </div>
        <motion.div style={reduce ? undefined : { rotateX, transformPerspective: 1800, transformOrigin: 'center top' }}>
          <RealScreenWindow
            screen={heroScreen}
            className="mx-auto max-w-[1120px]"
            topControls={
              <div className="hidden rounded-full border border-line bg-white p-0.5 text-[11px] font-medium md:flex">
                {heroTabs.map((tab) => (
                  <button
                    key={tab.key}
                    type="button"
                    onClick={() => setHeroScreen(tab.key)}
                    className={`rounded-full px-2.5 py-1 transition ${
                      heroScreen === tab.key ? 'bg-forest font-semibold text-ivory' : 'text-muted hover:text-ink'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
            }
          />
        </motion.div>
      </motion.div>
    </section>
  )
}
