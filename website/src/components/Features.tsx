import { Bell, Check, Clock, Package, Receipt, TriangleAlert, TrendingUp } from 'lucide-react'
import type { ReactNode } from 'react'
import { RealBillingToggleWindow, RealScreenWindow } from './RealScreens'
import { Eyebrow, Parallax, Reveal } from './primitives'

type Feature = {
  code: string
  tag: string
  title: string
  lead: string
  hint: string
  points: string[]
  panel: string
  mock: ReactNode
  float: ReactNode
  floatPosition: string
}

const floatBase =
  'hidden items-center gap-2.5 rounded-2xl border border-line bg-white px-4 py-3 text-[13px] shadow-float sm:flex'

const features: Feature[] = [
  {
    code: '01',
    tag: 'Counter POS & Voice',
    title: 'Intelligent Billing',
    lead: 'A counter that never keeps a customer waiting. Scan, speak or search and print in a single flow.',
    hint: 'Switch between Voice modal and POS cart, or click to expand',
    points: [
      'Barcode scanning, keyboard shortcuts & fast medicine search',
      'Offline multilingual voice billing (English, Hindi, Marathi) with stock check',
      'GST applied accurately to every line and invoice',
      'Cash, UPI, card, split, hold bills, refunds & due payments',
    ],
    panel: 'bg-mist',
    mock: <RealBillingToggleWindow />,
    float: (
      <div className={floatBase}>
        <span className="grid h-8 w-8 place-items-center rounded-full bg-forest/10 text-forest">
          <Receipt size={16} />
        </span>
        <span>
          <span className="block font-semibold">Voice to cart</span>
          <span className="block text-[11.5px] text-muted">Stock verified before billing</span>
        </span>
      </div>
    ),
    floatPosition: '-bottom-5 left-4 lg:-left-8',
  },
  {
    code: '02',
    tag: 'Stockroom & FEFO',
    title: 'Inventory Intelligence',
    lead: 'Know what is on the shelf, what is about to expire and what has stopped moving.',
    hint: 'Click screenshot to view full inventory screen',
    points: [
      'Batch-wise stock with expiry dates and rack visibility',
      'Oldest expiry (FEFO) is picked first automatically at billing',
      'Low-stock and near-expiry alerts before write-offs happen',
      'Dead and slow stock reports to free up working capital',
    ],
    panel: 'bg-paper',
    mock: <RealScreenWindow screen="Inventory" />,
    float: (
      <div className={floatBase}>
        <span className="grid h-8 w-8 place-items-center rounded-full bg-[#F6DCD7] text-[#9B3A2D]">
          <Clock size={16} />
        </span>
        <span>
          <span className="block font-semibold">Low-stock alerts</span>
          <span className="block text-[11.5px] text-muted">Minimum thresholds highlighted live</span>
        </span>
      </div>
    ),
    floatPosition: '-top-5 right-4 lg:-right-8',
  },
  {
    code: '03',
    tag: 'AI Supplier Desk',
    title: 'Smart Purchasing',
    lead: 'Turn a supplier bill into a purchase entry without retyping every line.',
    hint: 'Click screenshot to inspect the AI Bill Entry table',
    points: [
      'AI reads the supplier bill and fills the purchase form',
      'Unusual rates or quantities are highlighted for quick review',
      'Supplier ledger with payments and credit tracked',
      'Purchase returns handled cleanly in the same place',
    ],
    panel: 'bg-[#DCE5D8]',
    mock: <RealScreenWindow screen="Purchases" />,
    float: (
      <div className={floatBase}>
        <span className="grid h-8 w-8 place-items-center rounded-full bg-[#F6EBD0] text-[#8A6516]">
          <TriangleAlert size={16} />
        </span>
        <span>
          <span className="block font-semibold">Scan Bill (AI)</span>
          <span className="block text-[11.5px] text-muted">Batch, expiry, free qty &amp; GST auto-filled</span>
        </span>
      </div>
    ),
    floatPosition: '-bottom-5 right-4 lg:-right-8',
  },
  {
    code: '04',
    tag: 'Owner Insights',
    title: 'Business Analytics',
    lead: 'Clear answers about revenue, profit and who owes you money, without a spreadsheet.',
    hint: 'Click screenshot to inspect daily sales, GST and profit columns',
    points: [
      'Sales, gross profit and margin compared by period',
      'GST report summarising output and input tax',
      'Outstanding ageing by customer and clinic',
      'Store expenses and net profit in one view',
    ],
    panel: 'bg-paper',
    mock: <RealScreenWindow screen="Reports" />,
    float: (
      <div className={floatBase}>
        <span className="grid h-8 w-8 place-items-center rounded-full bg-forest/10 text-forest">
          <TrendingUp size={16} />
        </span>
        <span>
          <span className="block font-semibold">Live profit &amp; GST</span>
          <span className="block text-[11.5px] text-muted">Daily, weekly and monthly breakdown</span>
        </span>
      </div>
    ),
    floatPosition: '-top-5 left-4 lg:-left-8',
  },
  {
    code: '05',
    tag: 'Digital Storefront',
    title: 'Online Pharmacy Store',
    lead: 'A storefront with your pharmacy’s name on it, ready for customers on any phone.',
    hint: 'Click screenshot to view the full online storefront',
    points: [
      'Branded storefront carrying your pharmacy’s name and domain',
      'Home delivery and store pickup options at checkout',
      'Choice of curated themes and layouts',
      'Live catalogue managed directly from inside Mediverse',
    ],
    panel: 'bg-mist',
    mock: <RealScreenWindow screen="Storefront" />,
    float: (
      <div className={floatBase}>
        <span className="grid h-8 w-8 place-items-center rounded-full bg-forest/10 text-forest">
          <Package size={16} />
        </span>
        <span>
          <span className="block font-semibold">Delivery or pickup</span>
          <span className="block text-[11.5px] text-muted">Customers choose at checkout</span>
        </span>
      </div>
    ),
    floatPosition: '-bottom-5 left-4 lg:-left-8',
  },
  {
    code: '06',
    tag: 'Background Workflows',
    title: 'Intelligent Automation',
    lead: 'Routine follow-ups that run on their own, so your team can stay with customers.',
    hint: 'Click screenshot to inspect customer balance & overdue tracking',
    points: [
      'Payment reminders for outstanding credit balances',
      'Invoices sent by email as clean PDFs',
      'WhatsApp replies to customer stock enquiries',
      'Expiry digests before near-expiry stock becomes a loss',
    ],
    panel: 'bg-[#DCE5D8]',
    mock: <RealScreenWindow screen="Reminders" />,
    float: (
      <div className={floatBase}>
        <span className="grid h-8 w-8 place-items-center rounded-full bg-forest/10 text-forest">
          <Bell size={16} />
        </span>
        <span>
          <span className="block font-semibold">Automated dues tracking</span>
          <span className="block text-[11.5px] text-muted">Filter by overdue days &amp; balance</span>
        </span>
      </div>
    ),
    floatPosition: '-top-5 right-4 lg:-right-8',
  },
]

function FeatureRow({ feature, flip }: { feature: Feature; flip: boolean }) {
  return (
    <Reveal>
      <article className="grid items-center gap-10 lg:grid-cols-12 lg:gap-14">
        <div className={`lg:col-span-5 ${flip ? 'lg:order-2' : ''}`}>
          <div className="flex items-center gap-2.5 text-[11.5px] font-semibold uppercase tracking-[0.18em] text-forest">
            <span>{feature.code}</span>
            <span className="h-px w-5 bg-forest/30" />
            <span className="text-muted">{feature.tag}</span>
          </div>
          <h3 className="display mt-3 text-[clamp(2.4rem,4.4vw,3.8rem)] text-ink">{feature.title}</h3>
          <p className="mt-4 max-w-[30rem] text-[17px] leading-relaxed text-muted">{feature.lead}</p>
          <ul className="mt-8 max-w-[30rem] divide-y divide-line border-y border-line">
            {feature.points.map((point) => (
              <li key={point} className="flex items-start gap-3 py-3.5 text-[15.5px]">
                <Check size={17} className="mt-[3px] shrink-0 text-forest" strokeWidth={2.4} />
                <span>{point}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className={`lg:col-span-7 ${flip ? 'lg:order-1' : ''}`}>
          <div className={`relative rounded-[32px] p-4 sm:p-6 lg:p-8 ${feature.panel}`}>
            <Parallax distance={14}>{feature.mock}</Parallax>
            <div className={`${feature.floatPosition} absolute z-10`}>{feature.float}</div>
          </div>
          <p className="mt-3 text-center text-[12px] font-medium text-muted">{feature.hint}</p>
        </div>
      </article>
    </Reveal>
  )
}

export function Features() {
  return (
    <section id="features" className="pb-16 pt-8 sm:pb-24">
      <div className="wrap">
        <Reveal className="max-w-[46rem]">
          <Eyebrow>Core capabilities</Eyebrow>
          <h2 className="display mt-4 text-[clamp(2.8rem,6vw,5.2rem)]">Six ways Mediverse runs your pharmacy.</h2>
          <p className="mt-6 max-w-[34rem] text-[17px] leading-relaxed text-muted sm:text-[19px]">
            Each part of the platform is designed for one job, and every part shares the same stock, customers and sales.
          </p>
        </Reveal>
        <div className="mt-16 flex flex-col gap-24 sm:mt-24 sm:gap-32">
          {features.map((feature, index) => (
            <FeatureRow key={feature.title} feature={feature} flip={index % 2 === 1} />
          ))}
        </div>
      </div>
    </section>
  )
}
