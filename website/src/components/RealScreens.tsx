import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { Expand, Mic, Receipt, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import billingImg from '../assets/screenshots/billing.png'
import dashboardImg from '../assets/screenshots/dashboard.png'
import inventoryImg from '../assets/screenshots/inventory.png'
import purchasesImg from '../assets/screenshots/purchases.png'
import remindersImg from '../assets/screenshots/reminders.png'
import reportsImg from '../assets/screenshots/reports.png'
import storefrontDesktopImg from '../assets/screenshots/storefront-desktop.png'
import storefrontMobileImg from '../assets/screenshots/storefront-mobile.png'
import voiceBillingImg from '../assets/screenshots/voice-billing.png'

export type ScreenKey =
  | 'Dashboard'
  | 'Billing'
  | 'VoiceBilling'
  | 'Inventory'
  | 'Purchases'
  | 'Reports'
  | 'Reminders'
  | 'Storefront'

export const SCREEN_MAP: Record<ScreenKey, { src: string; alt: string; title: string; badge: string }> = {
  Dashboard: {
    src: dashboardImg,
    alt: 'Mediverse pharmacy dashboard showing live sales, profit, bills, 30-day revenue chart and stock alerts',
    title: 'Mediverse · Dashboard',
    badge: 'Live Overview',
  },
  Billing: {
    src: billingImg,
    alt: 'Mediverse POS billing counter with voice-added items, UPI payment mode and real-time GST grand total',
    title: 'Mediverse · Counter Billing',
    badge: 'POS & GST',
  },
  VoiceBilling: {
    src: voiceBillingImg,
    alt: 'Mediverse offline Voice Billing modal showing transcribed order matched against pharmacy inventory',
    title: 'Mediverse · Voice Billing',
    badge: 'Offline STT',
  },
  Inventory: {
    src: inventoryImg,
    alt: 'Mediverse inventory screen displaying medicines, barcodes, stock levels, GST and suppliers',
    title: 'Mediverse · Inventory',
    badge: 'Batch & Stock',
  },
  Purchases: {
    src: purchasesImg,
    alt: 'Mediverse purchase bill entry screen with Gemini AI bill scan, batch, expiry and discount breakdown',
    title: 'Mediverse · Smart Purchases',
    badge: 'AI Bill Entry',
  },
  Reports: {
    src: reportsImg,
    alt: 'Mediverse sales, GST and profit reports broken down by date',
    title: 'Mediverse · Business Reports',
    badge: 'Profit & GST',
  },
  Reminders: {
    src: remindersImg,
    alt: 'Mediverse payment reminders view listing outstanding customers, balances and overdue days',
    title: 'Mediverse · Payment Reminders',
    badge: 'Auto Follow-ups',
  },
  Storefront: {
    src: storefrontDesktopImg,
    alt: 'Mediverse online pharmacy storefront for Lotus Medical Store with home delivery and pickup options',
    title: 'lotus.mediverse · Online Storefront',
    badge: 'Live Store',
  },
}

function Lightbox({
  open,
  src,
  alt,
  title,
  onClose,
}: {
  open: boolean
  src: string
  alt: string
  title: string
  onClose: () => void
}) {
  const reduce = useReducedMotion()

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = prev
    }
  }, [open, onClose])

  return (
    <AnimatePresence>
      {open ? (
        <motion.div
          className="fixed inset-0 z-[120] flex items-center justify-center bg-deep/85 p-4 backdrop-blur-md sm:p-8"
          initial={reduce ? false : { opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) onClose()
          }}
        >
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-label={title}
            className="relative w-full max-w-[1260px] overflow-hidden rounded-2xl border border-ivory/15 bg-white shadow-float"
            initial={reduce ? false : { opacity: 0, scale: 0.97, y: 12 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.98 }}
            transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
          >
            <div className="flex items-center justify-between border-b border-line bg-paper px-4 py-2.5">
              <span className="text-[12.5px] font-semibold text-ink">{title}</span>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close full-screen preview"
                className="grid h-8 w-8 place-items-center rounded-full text-muted transition hover:bg-white hover:text-ink"
              >
                <X size={17} />
              </button>
            </div>
            <img src={src} alt={alt} className="max-h-[82vh] w-full object-contain bg-ivory" />
          </motion.div>
        </motion.div>
      ) : null}
    </AnimatePresence>
  )
}

export function RealScreenWindow({
  screen,
  topControls,
  className = '',
  darkFrame = false,
}: {
  screen: ScreenKey
  topControls?: ReactNode
  className?: string
  darkFrame?: boolean
}) {
  const [zoomed, setZoomed] = useState(false)
  const item = SCREEN_MAP[screen]

  return (
    <>
      <div
        className={`group overflow-hidden rounded-2xl border bg-white shadow-float ${
          darkFrame ? 'border-ivory/15' : 'border-line'
        } ${className}`}
      >
        <div className="flex min-h-10 flex-wrap items-center justify-between gap-2 border-b border-line bg-paper px-3.5 py-1.5 sm:px-4">
          <div className="flex items-center gap-2">
            <span className="h-2.5 w-2.5 rounded-full bg-[#D8DCD3]" />
            <span className="h-2.5 w-2.5 rounded-full bg-[#D8DCD3]" />
            <span className="h-2.5 w-2.5 rounded-full bg-[#D8DCD3]" />
            <span className="ml-2 text-[11.5px] font-medium text-muted">{item.title}</span>
          </div>

          <div className="flex items-center gap-2">
            {topControls}
            <span className="hidden rounded-full bg-forest/10 px-2.5 py-0.5 text-[10.5px] font-semibold text-forest sm:inline-flex">
              {item.badge}
            </span>
            <button
              type="button"
              onClick={() => setZoomed(true)}
              aria-label={`Expand ${item.title}`}
              className="grid h-7 w-7 place-items-center rounded-full border border-line bg-white text-muted transition hover:border-forest hover:text-forest"
            >
              <Expand size={13} />
            </button>
          </div>
        </div>

        <div
          onClick={() => setZoomed(true)}
          className="relative cursor-zoom-in overflow-hidden bg-ivory"
        >
          <AnimatePresence mode="wait" initial={false}>
            <motion.img
              key={screen}
              src={item.src}
              alt={item.alt}
              className="block h-auto w-full object-cover object-top"
              initial={{ opacity: 0.45 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0.45 }}
              transition={{ duration: 0.22 }}
            />
          </AnimatePresence>
        </div>
      </div>

      <Lightbox open={zoomed} src={item.src} alt={item.alt} title={item.title} onClose={() => setZoomed(false)} />
    </>
  )
}

export function RealBillingToggleWindow() {
  const [view, setView] = useState<'Billing' | 'VoiceBilling'>('VoiceBilling')

  return (
    <RealScreenWindow
      screen={view}
      topControls={
        <div className="flex rounded-full border border-line bg-white p-0.5 text-[11px] font-semibold">
          <button
            type="button"
            onClick={() => setView('VoiceBilling')}
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 transition ${
              view === 'VoiceBilling' ? 'bg-forest text-ivory' : 'text-muted hover:text-ink'
            }`}
          >
            <Mic size={11} /> Voice modal
          </button>
          <button
            type="button"
            onClick={() => setView('Billing')}
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 transition ${
              view === 'Billing' ? 'bg-forest text-ivory' : 'text-muted hover:text-ink'
            }`}
          >
            <Receipt size={11} /> POS cart
          </button>
        </div>
      }
    />
  )
}

export function RealPhoneStore() {
  const [zoomed, setZoomed] = useState(false)
  return (
    <>
      <button
        type="button"
        onClick={() => setZoomed(true)}
        aria-label="Expand mobile storefront screenshot"
        className="group relative mx-auto block h-[500px] w-[248px] overflow-hidden rounded-[38px] border-[7px] border-deep bg-deep shadow-float transition hover:-translate-y-1"
      >
        <div className="pointer-events-none absolute left-1/2 top-2 z-10 h-4 w-20 -translate-x-1/2 rounded-full bg-deep" />
        <img
          src={storefrontMobileImg}
          alt="Mediverse mobile online pharmacy storefront screenshot"
          className="h-full w-full rounded-[30px] object-cover object-top"
        />
      </button>
      <Lightbox
        open={zoomed}
        src={storefrontMobileImg}
        alt="Mediverse mobile online pharmacy storefront screenshot"
        title="Mediverse · Mobile Pharmacy Storefront"
        onClose={() => setZoomed(false)}
      />
    </>
  )
}
