import { motion, useReducedMotion, useScroll, useTransform } from 'framer-motion'
import { Check, Package, ScanLine, TriangleAlert } from 'lucide-react'
import { useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Eyebrow, Reveal } from './primitives'

type Stage = {
  title: string
  text: string
  outcome: string
  visual: ReactNode
}

const barWidths = [88, 62, 80, 54, 72, 66, 84, 58]

function InvoiceVisual() {
  return (
    <div className="mx-auto w-[150px] rounded-lg border border-line bg-white p-3 shadow-soft">
      <div className="text-[8px] font-bold tracking-wide text-muted">TAX INVOICE</div>
      <div className="mt-2 space-y-1.5">
        {barWidths.map((w, i) => (
          <div key={i} className="h-1.5 rounded-full bg-paper" style={{ width: `${w}%` }} />
        ))}
      </div>
    </div>
  )
}

function ExtractionVisual() {
  const chips = ['Item', 'Batch', 'Expiry', 'Qty', 'Rate']
  return (
    <div className="relative mx-auto w-[190px]">
      <div className="relative overflow-hidden rounded-lg border border-line bg-white p-3 shadow-soft">
        <div className="space-y-1.5">
          {barWidths.slice(0, 5).map((w, i) => (
            <div key={i} className="h-1.5 rounded-full bg-forest/20" style={{ width: `${w}%` }} />
          ))}
        </div>
        <div className="scan-beam absolute inset-x-0 top-1 h-8 bg-gradient-to-b from-forest/0 via-forest/25 to-forest/0" />
      </div>
      <div className="mt-3 flex flex-wrap justify-center gap-1.5">
        {chips.map((chip) => (
          <span key={chip} className="rounded-full bg-forest px-2.5 py-1 text-[10px] font-semibold text-ivory">
            {chip}
          </span>
        ))}
      </div>
    </div>
  )
}

function VerificationVisual() {
  const rows: Array<[string, boolean]> = [
    ['Paracetamol 650 mg', true],
    ['Pantoprazole 40 mg', true],
    ['Metformin 500 mg', false],
  ]
  return (
    <div className="mx-auto w-[210px] rounded-lg border border-line bg-white p-2.5 shadow-soft">
      {rows.map(([name, ok]) => (
        <div
          key={name}
          className={`flex items-center justify-between rounded-md px-2 py-2 text-[11.5px] ${ok ? '' : 'bg-[#F6DCD7]/70'}`}
        >
          <span className="font-medium">{name}</span>
          {ok ? (
            <Check size={14} className="text-forest" strokeWidth={2.6} />
          ) : (
            <span className="flex items-center gap-1 text-[10.5px] font-semibold text-[#9B3A2D]">
              <TriangleAlert size={12} /> Check
            </span>
          )}
        </div>
      ))}
    </div>
  )
}

function EntryVisual() {
  return (
    <div className="mx-auto w-[210px] rounded-lg border border-line bg-white p-3 shadow-soft">
      <div className="flex items-center gap-2.5">
        <span className="grid h-9 w-9 place-items-center rounded-lg bg-mist text-forest">
          <Package size={17} />
        </span>
        <div className="min-w-0">
          <div className="truncate text-[12px] font-semibold">Paracetamol 650 mg</div>
          <div className="text-[10.5px] text-muted">Batch PC2511 · Exp 03/28</div>
        </div>
      </div>
      <div className="mt-3 flex items-center justify-between rounded-md bg-forest px-3 py-2 text-ivory">
        <span className="text-[11px]">Stock added</span>
        <span className="num text-[13px] font-semibold">+200</span>
      </div>
    </div>
  )
}

const stages: Stage[] = [
  {
    title: 'Invoice',
    text: 'Photograph or upload the supplier’s bill as it arrives.',
    outcome: 'Works with distributor PDFs and clear counter photos.',
    visual: <InvoiceVisual />,
  },
  {
    title: 'Intelligent extraction',
    text: 'AI reads the supplier, items, batches, expiry dates and rates.',
    outcome: 'No manually typing 40-line wholesale bills line by line.',
    visual: <ExtractionVisual />,
  },
  {
    title: 'Verification',
    text: 'Unusual values are highlighted, so you review only what matters.',
    outcome: 'Flags mismatched purchase rates, free-scheme qty or odd expiry dates.',
    visual: <VerificationVisual />,
  },
  {
    title: 'Purchase entry',
    text: 'Save once. Stock and batch records update, with payments tracked against the supplier.',
    outcome: 'Updates branch inventory, GST input credit and supplier ledger together.',
    visual: <EntryVisual />,
  },
]

export function PurchaseFlow() {
  const ref = useRef<HTMLDivElement>(null)
  const reduce = useReducedMotion()
  const [selected, setSelected] = useState(0)
  const { scrollYProgress } = useScroll({ target: ref, offset: ['start 0.75', 'end 0.7'] })
  const scaleX = useTransform(scrollYProgress, [0, 1], [0, 1])

  return (
    <section className="bg-paper py-24 sm:py-32">
      <div className="wrap" ref={ref}>
        <Reveal className="max-w-[46rem]">
          <Eyebrow>AI purchase workflow</Eyebrow>
          <h2 className="display mt-4 text-[clamp(2.8rem,6vw,5.2rem)]">From invoice to inventory. Effortlessly.</h2>
          <p className="mt-6 max-w-[34rem] text-[17px] leading-relaxed text-muted sm:text-[19px]">
            Purchase entry is the slowest part of most pharmacies. Mediverse reads the bill, so your team checks instead of
            typing.
          </p>
        </Reveal>

        <div className="relative mt-16 sm:mt-24">
          <div aria-hidden="true" className="absolute inset-x-[12.5%] top-[18px] hidden h-px bg-line lg:block">
            <motion.div
              className="h-px origin-left bg-forest"
              style={reduce ? { transform: 'scaleX(1)' } : { scaleX }}
            />
          </div>
          <ol className="grid gap-8 sm:grid-cols-2 lg:grid-cols-4 lg:gap-8">
            {stages.map((stage, index) => {
              const active = selected === index
              return (
                <li key={stage.title} className="flex flex-col items-center text-center">
                  <button
                    type="button"
                    onClick={() => setSelected(index)}
                    className={`relative z-10 grid h-9 w-9 place-items-center rounded-full border text-[13px] font-semibold transition ${
                      active
                        ? 'border-forest bg-forest text-ivory shadow-soft'
                        : 'border-forest bg-paper text-forest hover:bg-mist'
                    }`}
                  >
                    {index + 1}
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelected(index)}
                    className={`mt-6 flex h-[176px] w-full items-center justify-center rounded-[24px] px-3 transition ${
                      active ? 'bg-mist ring-1 ring-forest/25 shadow-soft' : 'bg-mist/60 hover:bg-mist/90'
                    }`}
                  >
                    {stage.visual}
                  </button>
                  <h3 className="mt-6 text-[18px] font-semibold tracking-tight">{stage.title}</h3>
                  <p className="mt-2 max-w-[17rem] text-[15px] leading-relaxed text-muted">{stage.text}</p>
                </li>
              )
            })}
          </ol>
        </div>

        <div className="mt-10 flex flex-col items-center justify-between gap-4 rounded-2xl border border-line bg-white/80 px-5 py-4 text-center sm:flex-row sm:text-left">
          <div className="flex items-center gap-2.5 text-[14px] text-ink">
            <span className="rounded-full bg-forest px-2.5 py-0.5 text-[11px] font-semibold text-ivory">
              Step {selected + 1} · {stages[selected].title}
            </span>
            <span className="font-medium">{stages[selected].outcome}</span>
          </div>
          <p className="flex items-center gap-2 text-[12.5px] text-muted">
            <ScanLine size={14} className="shrink-0 text-forest" />
            Always verify extracted rates against the paper bill before saving.
          </p>
        </div>
      </div>
    </section>
  )
}
