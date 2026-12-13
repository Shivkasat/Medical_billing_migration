import { Bell, Check, Clock, Package, Receipt, TriangleAlert, TrendingUp } from 'lucide-react'
import type { ReactNode } from 'react'
import { AnalyticsMock, AutomationMock, BillingMock, InventoryMock, PurchaseMock, StoreMock } from './mockups'
import { Parallax, ScaledStage } from './primitives'

type Feature = {
  title: string
  lead: string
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
    title: 'Intelligent Billing',
    lead: 'A counter that never keeps a customer waiting. Scan, bill and print in a single flow.',
    points: [
      'Barcode scanning and fast medicine search',
      'GST applied to every bill',
      'Cash, UPI, card, split and due payments',
      'Hold bills, refunds and printable invoices',
    ],
    panel: 'bg-mist',
    mock: (
      <ScaledStage width={560} height={440} minScale={0.55} maxScale={1.2}>
        <BillingMock />
      </ScaledStage>
    ),
    float: (
      <div className={floatBase}>
        <span className="grid h-8 w-8 place-items-center rounded-full bg-forest/10 text-forest">
          <Receipt size={16} />
        </span>
        <span>
          <span className="block font-semibold">Bill saved</span>
          <span className="block text-[11.5px] text-muted">Invoice ready to print or share</span>
        </span>
      </div>
    ),
    floatPosition: '-bottom-5 left-4 lg:-left-8',
  },
  {
    title: 'Inventory Intelligence',
    lead: 'Know what is on the shelf, what is about to expire and what has stopped moving.',
    points: [
      'Batch-wise stock with expiry dates',
      'Oldest expiry is sold first at billing',
      'Low-stock and expiry alerts',
      'Dead and slow stock reports',
    ],
    panel: 'bg-paper',
    mock: (
      <ScaledStage width={560} height={440} minScale={0.55} maxScale={1.2}>
        <InventoryMock />
      </ScaledStage>
    ),
    float: (
      <div className={floatBase}>
        <span className="grid h-8 w-8 place-items-center rounded-full bg-[#F6DCD7] text-[#9B3A2D]">
          <Clock size={16} />
        </span>
        <span>
          <span className="block font-semibold">Cetirizine 10 mg</span>
          <span className="block text-[11.5px] text-muted">Batch CZ2417 expires in 23 days</span>
        </span>
      </div>
    ),
    floatPosition: '-top-5 right-4 lg:-right-8',
  },
  {
    title: 'Smart Purchasing',
    lead: 'Turn a supplier bill into a purchase entry without retyping every line.',
    points: [
      'AI reads the bill and fills the purchase form',
      'Unusual values are highlighted for review',
      'Supplier ledger with payments tracked',
      'Purchase returns handled in the same place',
    ],
    panel: 'bg-[#DCE5D8]',
    mock: (
      <ScaledStage width={560} height={440} minScale={0.55} maxScale={1.2}>
        <PurchaseMock />
      </ScaledStage>
    ),
    float: (
      <div className={floatBase}>
        <span className="grid h-8 w-8 place-items-center rounded-full bg-[#F6EBD0] text-[#8A6516]">
          <TriangleAlert size={16} />
        </span>
        <span>
          <span className="block font-semibold">1 value to check</span>
          <span className="block text-[11.5px] text-muted">Everything else matched</span>
        </span>
      </div>
    ),
    floatPosition: '-bottom-5 right-4 lg:-right-8',
  },
  {
    title: 'Business Analytics',
    lead: 'Clear answers about revenue, profit and who owes you money, without a spreadsheet.',
    points: [
      'Sales, gross profit and margin by period',
      'GST report for output and input tax',
      'Outstanding ageing by customer',
      'Expenses and net profit',
    ],
    panel: 'bg-paper',
    mock: (
      <ScaledStage width={560} height={440} minScale={0.55} maxScale={1.2}>
        <AnalyticsMock />
      </ScaledStage>
    ),
    float: (
      <div className={floatBase}>
        <span className="grid h-8 w-8 place-items-center rounded-full bg-forest/10 text-forest">
          <TrendingUp size={16} />
        </span>
        <span>
          <span className="block font-semibold">Revenue up 9.6%</span>
          <span className="block text-[11.5px] text-muted">Compared with the previous period</span>
        </span>
      </div>
    ),
    floatPosition: '-top-5 left-4 lg:-left-8',
  },
  {
    title: 'Online Pharmacy Store',
    lead: 'A storefront with your pharmacy’s name on it, ready for customers on any phone.',
    points: [
      'Branded storefront for your pharmacy',
      'Home delivery and store pickup options',
      'Choice of themes and layouts',
      'Managed from inside Mediverese',
    ],
    panel: 'bg-mist',
    mock: (
      <ScaledStage width={560} height={440} minScale={0.55} maxScale={1.2}>
        <StoreMock />
      </ScaledStage>
    ),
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
    title: 'Intelligent Automation',
    lead: 'Routine follow-ups that run on their own, so your team can stay with customers.',
    points: [
      'Payment reminders for outstanding balances',
      'Invoices sent by email as PDF',
      'WhatsApp replies to stock enquiries',
      'Expiry alerts before stock is lost',
    ],
    panel: 'bg-[#DCE5D8]',
    mock: (
      <ScaledStage width={560} height={440} minScale={0.55} maxScale={1.2}>
        <AutomationMock />
      </ScaledStage>
    ),
    float: (
      <div className={floatBase}>
        <span className="grid h-8 w-8 place-items-center rounded-full bg-forest/10 text-forest">
          <Bell size={16} />
        </span>
        <span>
          <span className="block font-semibold">Reminder sent</span>
          <span className="block text-[11.5px] text-muted">Rajesh Traders · ₹12,400</span>
        </span>
      </div>
    ),
    floatPosition: '-top-5 right-4 lg:-right-8',
  },
]

function FeatureRow({ feature, flip }: { feature: Feature; flip: boolean }) {
  return (
    <article className="grid items-center gap-10 lg:grid-cols-12 lg:gap-14">
      <div className={`lg:col-span-5 ${flip ? 'lg:order-2' : ''}`}>
        <h3 className="display text-[clamp(2.4rem,4.4vw,3.8rem)] text-ink">{feature.title}</h3>
        <p className="mt-5 max-w-[30rem] text-[17px] leading-relaxed text-muted">{feature.lead}</p>
        <ul className="mt-8 max-w-[30rem] divide-y divide-line border-y border-line">
          {feature.points.map((point) => (
            <li key={point} className="flex items-start gap-3 py-3.5 text-[15.5px]">
              <Check size={17} className="mt-[3px] shrink-0 text-forest" strokeWidth={2.4} />
              {point}
            </li>
          ))}
        </ul>
      </div>
      <div className={`lg:col-span-7 ${flip ? 'lg:order-1' : ''}`}>
        <div className={`relative rounded-[32px] p-4 sm:p-8 lg:p-10 ${feature.panel}`}>
          <Parallax distance={18}>{feature.mock}</Parallax>
          <div className={`${feature.floatPosition} absolute z-10`}>{feature.float}</div>
        </div>
      </div>
    </article>
  )
}

export function Features() {
  return (
    <section id="features" className="pb-16 pt-8 sm:pb-24">
      <div className="wrap">
        <div className="max-w-[46rem]">
          <h2 className="display text-[clamp(2.8rem,6vw,5.2rem)]">Six ways Mediverese runs your pharmacy.</h2>
          <p className="mt-6 max-w-[34rem] text-[17px] leading-relaxed text-muted sm:text-[19px]">
            Each part of the platform is designed for one job, and every part shares the same stock, customers and sales.
          </p>
        </div>
        <div className="mt-16 flex flex-col gap-24 sm:mt-24 sm:gap-32">
          {features.map((feature, index) => (
            <FeatureRow key={feature.title} feature={feature} flip={index % 2 === 1} />
          ))}
        </div>
      </div>
    </section>
  )
}
