import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { Check, Copy, X } from 'lucide-react'
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { CONTACT_EMAIL } from './config'

export type DialogKind = 'demo' | 'privacy' | 'terms'

type DialogApi = {
  open: (kind: DialogKind) => void
}

const DialogContext = createContext<DialogApi>({ open: () => {} })

export function useDialog(): DialogApi {
  return useContext(DialogContext)
}

export function DialogProvider({ children }: { children: ReactNode }) {
  const [kind, setKind] = useState<DialogKind | null>(null)
  const open = useCallback((next: DialogKind) => setKind(next), [])
  const close = useCallback(() => setKind(null), [])
  const api = useMemo(() => ({ open }), [open])

  return (
    <DialogContext.Provider value={api}>
      {children}
      <DialogHost kind={kind} onClose={close} />
    </DialogContext.Provider>
  )
}

function DialogHost({ kind, onClose }: { kind: DialogKind | null; onClose: () => void }) {
  const reduce = useReducedMotion()
  const panelRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!kind) return
    const previous = document.activeElement as HTMLElement | null
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    const original = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const timer = window.setTimeout(() => {
      const first = panelRef.current?.querySelector<HTMLElement>('input, textarea, button')
      first?.focus()
    }, 60)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = original
      window.clearTimeout(timer)
      previous?.focus?.()
    }
  }, [kind, onClose])

  return (
    <AnimatePresence>
      {kind ? (
        <motion.div
          key="backdrop"
          className="fixed inset-0 z-[100] flex items-end justify-center bg-deep/60 p-0 backdrop-blur-sm sm:items-center sm:p-6"
          initial={reduce ? false : { opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.2 }}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) onClose()
          }}
        >
          <motion.div
            ref={panelRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="dialog-title"
            className="relative max-h-[92vh] w-full max-w-[540px] overflow-y-auto rounded-t-[28px] bg-ivory p-6 shadow-float sm:rounded-[28px] sm:p-9"
            initial={reduce ? false : { opacity: 0, y: 24 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 16 }}
            transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
          >
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="absolute right-4 top-4 grid h-9 w-9 place-items-center rounded-full text-muted transition hover:bg-paper hover:text-ink"
            >
              <X size={18} />
            </button>
            {kind === 'demo' ? <DemoForm /> : <LegalNotice kind={kind} onClose={onClose} />}
          </motion.div>
        </motion.div>
      ) : null}
    </AnimatePresence>
  )
}

const focusTopics = [
  'Counter & Voice Billing',
  'AI Purchase Entry',
  'Batch & Expiry',
  'Online Storefront',
  'WhatsApp Bot',
  'Multi-branch',
]

function DemoForm() {
  const [sent, setSent] = useState(false)
  const [copied, setCopied] = useState(false)
  const [copiedBody, setCopiedBody] = useState(false)
  const [selectedTopics, setSelectedTopics] = useState<string[]>(['Counter & Voice Billing'])
  const [summaryText, setSummaryText] = useState('')

  const toggleTopic = (topic: string) => {
    setSelectedTopics((prev) => (prev.includes(topic) ? prev.filter((item) => item !== topic) : [...prev, topic]))
  }

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const get = (key: string) => String(data.get(key) ?? '').trim()
    const subject = `Mediverse demo request - ${get('shop') || get('name')}`
    const body = [
      `Name: ${get('name')}`,
      `Pharmacy: ${get('shop')}`,
      `Phone: ${get('phone')}`,
      selectedTopics.length > 0 ? `Interested in: ${selectedTopics.join(', ')}` : '',
      '',
      get('note') || 'I would like to see a Mediverse demo.',
    ]
      .filter(Boolean)
      .join('\n')
    setSummaryText(body)
    window.location.href = `mailto:${CONTACT_EMAIL}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`
    setSent(true)
  }

  const copyAddress = async () => {
    try {
      await navigator.clipboard.writeText(CONTACT_EMAIL)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      setCopied(false)
    }
  }

  const copyRequest = async () => {
    try {
      await navigator.clipboard.writeText(summaryText)
      setCopiedBody(true)
      window.setTimeout(() => setCopiedBody(false), 2000)
    } catch {
      setCopiedBody(false)
    }
  }

  const field =
    'mt-1.5 w-full rounded-xl border border-line bg-white px-4 py-3 text-[15px] text-ink outline-none transition placeholder:text-muted/60 focus:border-forest focus:ring-4 focus:ring-forest/10'

  if (sent) {
    return (
      <div className="pr-6">
        <h2 id="dialog-title" className="display text-[2.4rem]">
          Almost there.
        </h2>
        <p className="mt-4 text-[15px] leading-relaxed text-muted">
          Your mail app should have opened with your request filled in. Press send there and we will reply to schedule
          your walkthrough. If nothing opened, copy the email address or request details below.
        </p>
        <div className="mt-6 flex flex-wrap items-center gap-3">
          <a
            href={`mailto:${CONTACT_EMAIL}`}
            className="rounded-full bg-forest px-5 py-3 text-sm font-semibold text-ivory transition hover:bg-deep"
          >
            {CONTACT_EMAIL}
          </a>
          <button
            type="button"
            onClick={copyAddress}
            className="inline-flex items-center gap-1.5 rounded-full border border-line px-4 py-3 text-sm font-semibold text-ink transition hover:border-forest"
          >
            {copied ? <Check size={14} /> : <Copy size={14} />}
            {copied ? 'Address copied' : 'Copy address'}
          </button>
          <button
            type="button"
            onClick={copyRequest}
            className="inline-flex items-center gap-1.5 rounded-full border border-line px-4 py-3 text-sm font-semibold text-ink transition hover:border-forest"
          >
            {copiedBody ? <Check size={14} /> : <Copy size={14} />}
            {copiedBody ? 'Request copied' : 'Copy request'}
          </button>
        </div>
      </div>
    )
  }

  return (
    <form onSubmit={onSubmit} className="pr-6">
      <h2 id="dialog-title" className="display text-[2.4rem]">
        See Mediverse in action.
      </h2>
      <p className="mt-3 text-[15px] leading-relaxed text-muted">
        Tell us about your pharmacy and we will arrange a walkthrough built around your workflow.
      </p>

      <div className="mt-5">
        <div className="text-xs font-semibold uppercase tracking-wider text-muted">What would you like to see?</div>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {focusTopics.map((topic) => {
            const on = selectedTopics.includes(topic)
            return (
              <button
                key={topic}
                type="button"
                onClick={() => toggleTopic(topic)}
                className={`rounded-full px-3 py-1 text-[12.5px] font-medium transition ${
                  on ? 'bg-forest text-ivory' : 'border border-line bg-white text-muted hover:text-ink'
                }`}
              >
                {topic}
              </button>
            )
          })}
        </div>
      </div>

      <div className="mt-5 grid gap-4">
        <label className="block text-sm font-medium">
          Your name
          <input name="name" required autoComplete="name" className={field} placeholder="Full name" />
        </label>
        <label className="block text-sm font-medium">
          Pharmacy name
          <input name="shop" required autoComplete="organization" className={field} placeholder="Store or business name" />
        </label>
        <label className="block text-sm font-medium">
          Phone number
          <input name="phone" required type="tel" autoComplete="tel" className={field} placeholder="Best number to reach you" />
        </label>
        <label className="block text-sm font-medium">
          Anything we should know? <span className="font-normal text-muted">(optional)</span>
          <textarea name="note" rows={2} className={field} placeholder="Number of counters, current software, questions" />
        </label>
      </div>
      <button
        type="submit"
        className="mt-6 w-full rounded-full bg-forest px-6 py-3.5 text-[15px] font-semibold text-ivory transition hover:bg-deep"
      >
        Request a demo
      </button>
      <p className="mt-3 text-center text-xs text-muted">Opens your email app with the request ready to send.</p>
    </form>
  )
}

function LegalNotice({ kind, onClose }: { kind: 'privacy' | 'terms'; onClose: () => void }) {
  const title = kind === 'privacy' ? 'Privacy Policy' : 'Terms of Service'
  return (
    <div className="pr-6">
      <h2 id="dialog-title" className="display text-[2.4rem]">
        {title}
      </h2>
      <p className="mt-4 text-[15px] leading-relaxed text-muted">
        The full {title.toLowerCase()} is being prepared and will be published here before general release. To request a
        copy in the meantime, write to{' '}
        <a className="font-semibold text-forest underline underline-offset-4" href={`mailto:${CONTACT_EMAIL}`}>
          {CONTACT_EMAIL}
        </a>
        .
      </p>
      <button
        type="button"
        onClick={onClose}
        className="mt-6 rounded-full bg-forest px-6 py-3 text-sm font-semibold text-ivory transition hover:bg-deep"
      >
        Close
      </button>
    </div>
  )
}
