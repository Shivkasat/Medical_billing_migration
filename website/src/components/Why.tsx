import { Check, Minus } from 'lucide-react'
import { Eyebrow, Reveal } from './primitives'

const statements = [
  {
    num: '01',
    title: 'Designed around your workflow.',
    text: 'Mediverse follows how a pharmacy really runs: scan or speak, bill, restock, reconcile. Nothing is bolted on, and nothing asks your team to work around the software.',
  },
  {
    num: '02',
    title: 'Clarity in every transaction.',
    text: 'Every bill, batch, payment and adjustment is recorded and traceable, with an audit trail for sensitive actions and permissions for every role.',
  },
  {
    num: '03',
    title: 'Powerful technology. Effortless experience.',
    text: 'AI reads supplier bills, local speech models transcribe counter orders, and automation handles reminders while your team looks after customers.',
  },
]

const comparisons = [
  {
    moment: 'Peak counter rush',
    before: 'Typing long brand names manually while a queue builds up',
    after: 'Barcode scan, keyboard shortcuts or offline voice billing in seconds',
  },
  {
    moment: 'Distributor invoices',
    before: 'Spending evenings retyping 40-line supplier bills into stock',
    after: 'Upload bill photo or PDF — review highlighted values and save',
  },
  {
    moment: 'Batch & expiry control',
    before: 'Discovering expired strips on shelves during yearly stock counts',
    after: 'FEFO sells oldest batches first and warns 60 days in advance',
  },
  {
    moment: 'Credit & stock enquiries',
    before: 'Chasing dues on paper and checking shelves for every phone call',
    after: 'Scheduled payment reminders and instant WhatsApp stock replies',
  },
]

export function Why() {
  return (
    <section id="why" className="bg-paper py-24 sm:py-32">
      <div className="wrap">
        <Reveal>
          <Eyebrow>Built for pharmacy reality</Eyebrow>
          <h2 className="display mt-4 text-[clamp(2.8rem,6vw,5.2rem)]">Why Mediverse.</h2>
        </Reveal>

        <div className="mt-14 sm:mt-20">
          {statements.map((item) => (
            <Reveal key={item.title}>
              <div className="grid gap-6 border-t border-ink/15 py-10 sm:py-14 lg:grid-cols-12 lg:gap-12">
                <div className="lg:col-span-7">
                  <span className="text-[11.5px] font-semibold tracking-[0.18em] text-forest">{item.num}</span>
                  <h3 className="display mt-2 text-[clamp(2.2rem,4.6vw,4rem)]">{item.title}</h3>
                </div>
                <p className="max-w-[30rem] text-[17px] leading-relaxed text-muted lg:col-span-5 lg:pt-8">{item.text}</p>
              </div>
            </Reveal>
          ))}
        </div>

        <Reveal className="mt-10 overflow-hidden rounded-[32px] border border-line bg-white shadow-soft">
          <div className="border-b border-line bg-mist/45 px-6 py-5 sm:px-9">
            <h3 className="text-[17px] font-semibold tracking-tight text-ink">
              What changes on day one at the pharmacy
            </h3>
          </div>
          <div className="divide-y divide-line">
            {comparisons.map((row) => (
              <div key={row.moment} className="grid gap-4 px-6 py-5 sm:px-9 lg:grid-cols-12 lg:items-center lg:gap-8">
                <div className="text-[14.5px] font-semibold text-ink lg:col-span-3">{row.moment}</div>
                <div className="flex items-start gap-2.5 text-[14.5px] text-muted lg:col-span-4">
                  <Minus size={15} className="mt-1 shrink-0 text-muted/70" />
                  <span>{row.before}</span>
                </div>
                <div className="flex items-start gap-2.5 text-[14.5px] font-medium text-forest lg:col-span-5">
                  <Check size={16} strokeWidth={2.5} className="mt-0.5 shrink-0 text-forest" />
                  <span>{row.after}</span>
                </div>
              </div>
            ))}
          </div>
        </Reveal>
      </div>
    </section>
  )
}
