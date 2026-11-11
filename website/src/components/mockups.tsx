import { AnimatePresence, motion } from 'framer-motion'
import {
  BarChart3,
  Bell,
  BellRing,
  Check,
  Globe,
  LayoutDashboard,
  Mail,
  Mic,
  Minus,
  Package,
  Plus,
  Receipt,
  RefreshCw,
  ScanLine,
  Search,
  ShoppingBag,
  Sparkles,
  Store,
  Truck,
  TriangleAlert,
} from 'lucide-react'
import { useState } from 'react'
import type { ReactNode } from 'react'
import { AreaLine, Bars, LogoMark } from './primitives'

/* ------------------------------------------------------------------ */
/* Shared mock pieces. Every figure below is illustrative sample data. */
/* ------------------------------------------------------------------ */

type Tone = 'ok' | 'warn' | 'risk' | 'neutral'

const toneClass: Record<Tone, string> = {
  ok: 'bg-forest/10 text-forest',
  warn: 'bg-[#F6EBD0] text-[#8A6516]',
  risk: 'bg-[#F6DCD7] text-[#9B3A2D]',
  neutral: 'bg-paper text-muted',
}

function Chip({ tone = 'neutral', children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10.5px] font-semibold ${toneClass[tone]}`}>
      {children}
    </span>
  )
}

export function Window({
  children,
  className = '',
  label = 'Mediverse',
  rightSlot,
}: {
  children: ReactNode
  className?: string
  label?: string
  rightSlot?: ReactNode
}) {
  return (
    <div className={`overflow-hidden rounded-2xl border border-line bg-white shadow-float ${className}`}>
      <div className="flex h-9 items-center gap-2 border-b border-line bg-paper px-4">
        <span className="h-2.5 w-2.5 rounded-full bg-[#D8DCD3]" />
        <span className="h-2.5 w-2.5 rounded-full bg-[#D8DCD3]" />
        <span className="h-2.5 w-2.5 rounded-full bg-[#D8DCD3]" />
        <span className="mx-auto text-[11px] font-medium text-muted">{label}</span>
        <span className="flex min-w-[40px] justify-end">{rightSlot}</span>
      </div>
      {children}
    </div>
  )
}

function Panel({ className = '', children }: { className?: string; children: ReactNode }) {
  return <div className={`rounded-xl border border-line bg-white ${className}`}>{children}</div>
}

function PanelTitle({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return (
    <div className="flex items-center justify-between">
      <span className="text-[12px] font-semibold text-ink">{children}</span>
      {right}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* Dashboard (hero + interactive full showcase)                        */
/* ------------------------------------------------------------------ */

export type ShowcaseModule = 'Dashboard' | 'Billing' | 'Inventory' | 'Purchases' | 'Reports'

const navItems: Array<{ label: string; icon: typeof LayoutDashboard; interactive?: ShowcaseModule }> = [
  { label: 'Dashboard', icon: LayoutDashboard, interactive: 'Dashboard' },
  { label: 'Billing', icon: Receipt, interactive: 'Billing' },
  { label: 'Inventory', icon: Package, interactive: 'Inventory' },
  { label: 'Purchases', icon: Truck, interactive: 'Purchases' },
  { label: 'Reports', icon: BarChart3, interactive: 'Reports' },
  { label: 'Reminders', icon: BellRing },
  { label: 'Website', icon: Globe },
]

function Sidebar({
  active,
  width,
  onSelect,
}: {
  active: string
  width: number
  onSelect?: (module: ShowcaseModule) => void
}) {
  return (
    <aside className="flex shrink-0 flex-col border-r border-line bg-paper/70 p-4" style={{ width }}>
      <div className="flex items-center gap-2 px-1 pb-4">
        <LogoMark size={22} />
        <span className="text-[11px] font-bold tracking-[0.2em]">MEDIVERSE</span>
      </div>
      <nav className="flex flex-col gap-1">
        {navItems.map((item) => {
          const Icon = item.icon
          const on = item.label === active
          const target = item.interactive
          const clickable = Boolean(onSelect && target)
          return (
            <button
              key={item.label}
              type="button"
              disabled={!clickable}
              onClick={() => {
                if (onSelect && target) onSelect(target)
              }}
              className={`flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[12.5px] transition ${
                on
                  ? 'bg-white font-semibold text-forest shadow-soft'
                  : clickable
                    ? 'text-muted hover:bg-white/70 hover:text-ink'
                    : 'cursor-default text-muted/70'
              }`}
            >
              <Icon size={15} strokeWidth={on ? 2.2 : 1.8} />
              <span className="flex-1">{item.label}</span>
              {clickable && !on ? <span className="h-1 w-1 rounded-full bg-forest/30" /> : null}
            </button>
          )
        })}
      </nav>
      <div className="mt-auto rounded-xl bg-forest p-3 text-ivory">
        <div className="text-[11px] font-semibold">Expiry watch</div>
        <div className="mt-0.5 text-[10.5px] leading-snug text-ivory/75">3 batches need attention this month.</div>
      </div>
    </aside>
  )
}

function Kpi({ label, value, note, tone = 'ok' }: { label: string; value: string; note: string; tone?: Tone }) {
  return (
    <Panel className="p-4">
      <div className="text-[11px] text-muted">{label}</div>
      <div className="num mt-1 text-[22px] font-semibold leading-none tracking-tight">{value}</div>
      <div className="mt-2">
        <Chip tone={tone}>{note}</Chip>
      </div>
    </Panel>
  )
}

type PeriodKey = 'Today' | '7 Days' | 'This Month'

const periodData: Record<
  PeriodKey,
  {
    subtitle: string
    sales: string
    salesNote: string
    profit: string
    profitNote: string
    purchases: string
    purchasesNote: string
    bills: string
    billsNote: string
    due: string
    dueNote: string
    bars: number[]
    salesSeries: number[]
    purchaseSeries: number[]
    topProducts: Array<[string, string, string]>
  }
> = {
  Today: {
    subtitle: 'Overview of your pharmacy today',
    sales: '₹1,86,420',
    salesNote: '+12.4% vs yesterday',
    profit: '₹31,870',
    profitNote: '+8.1%',
    purchases: '₹87,935',
    purchasesNote: '3 bills today',
    bills: '142',
    billsNote: 'Avg ₹1,313',
    due: '₹94,300',
    dueNote: '18 customers',
    bars: [62, 74, 58, 88, 96, 81, 112, 90, 104, 118, 99, 124, 131, 146],
    salesSeries: [48, 56, 52, 64, 70, 66, 78, 84, 80, 92, 98, 94, 108, 116],
    purchaseSeries: [36, 30, 44, 34, 52, 38, 40, 58, 36, 48, 62, 40, 50, 44],
    topProducts: [
      ['Paracetamol 650 mg', '1,240', '₹39,680'],
      ['Pantoprazole 40 mg', '688', '₹50,912'],
      ['Metformin 500 mg', '540', '₹14,310'],
      ['Cetirizine 10 mg', '502', '₹14,307'],
    ],
  },
  '7 Days': {
    subtitle: 'Rolling 7-day counter performance',
    sales: '₹11,94,800',
    salesNote: '+9.8% vs prior week',
    profit: '₹2,04,210',
    profitNote: '17.1% margin',
    purchases: '₹6,42,100',
    purchasesNote: '19 supplier bills',
    bills: '918',
    billsNote: 'Avg ₹1,301',
    due: '₹89,450',
    dueNote: '15 customers',
    bars: [84, 92, 88, 105, 114, 102, 126, 118, 132, 129, 140, 136, 148, 158],
    salesSeries: [62, 68, 72, 70, 82, 86, 84, 96, 92, 104, 112, 109, 121, 128],
    purchaseSeries: [42, 48, 39, 54, 46, 52, 48, 60, 45, 58, 52, 63, 49, 55],
    topProducts: [
      ['Pantoprazole 40 mg', '4,120', '₹3,04,880'],
      ['Paracetamol 650 mg', '7,840', '₹2,50,880'],
      ['Azithromycin 500 mg', '1,620', '₹1,91,160'],
      ['Metformin 500 mg', '3,290', '₹87,185'],
    ],
  },
  'This Month': {
    subtitle: 'Month-to-date across all counters',
    sales: '₹48,62,400',
    salesNote: '+14.2% vs last month',
    profit: '₹8,42,300',
    profitNote: '17.3% margin',
    purchases: '₹27,15,900',
    purchasesNote: '74 supplier bills',
    bills: '3,684',
    billsNote: 'Avg ₹1,320',
    due: '₹76,200',
    dueNote: '12 overdue',
    bars: [96, 104, 112, 108, 124, 130, 122, 138, 146, 142, 154, 160, 158, 172],
    salesSeries: [72, 76, 84, 88, 86, 94, 102, 106, 114, 118, 122, 130, 134, 142],
    purchaseSeries: [46, 54, 52, 60, 56, 62, 58, 66, 62, 70, 68, 74, 66, 72],
    topProducts: [
      ['Pantoprazole 40 mg', '16,420', '₹12,15,080'],
      ['Paracetamol 650 mg', '29,850', '₹9,55,200'],
      ['Azithromycin 500 mg', '6,180', '₹7,29,240'],
      ['Amlodipine 5 mg', '12,400', '₹3,96,800'],
    ],
  },
}

function ExpiryList() {
  const rows: Array<{ name: string; batch: string; when: string; tone: Tone }> = [
    { name: 'Cetirizine 10 mg', batch: 'CZ2417', when: '23 days', tone: 'risk' },
    { name: 'Pantoprazole 40 mg', batch: 'PN8820', when: '41 days', tone: 'warn' },
    { name: 'Azithromycin 500 mg', batch: 'AZ1109', when: '67 days', tone: 'neutral' },
  ]
  return (
    <Panel className="h-full p-4">
      <PanelTitle right={<TriangleAlert size={14} className="text-[#9B3A2D]" />}>Expiry alerts</PanelTitle>
      <div className="mt-3 flex flex-col">
        {rows.map((row) => (
          <div key={row.batch} className="flex items-center justify-between border-t border-line py-1.5 first:border-t-0">
            <div>
              <div className="text-[12px] font-medium">{row.name}</div>
              <div className="text-[10.5px] text-muted">Batch {row.batch}</div>
            </div>
            <Chip tone={row.tone}>{row.when}</Chip>
          </div>
        ))}
      </div>
    </Panel>
  )
}

function TopProducts({ rows }: { rows: Array<[string, string, string]> }) {
  return (
    <Panel className="h-full p-4">
      <PanelTitle right={<span className="text-[10.5px] text-muted">By revenue</span>}>Top products</PanelTitle>
      <div className="mt-2">
        {rows.map((row) => (
          <div
            key={row[0]}
            className="grid grid-cols-[1fr_64px_88px] items-center border-t border-line py-1.5 text-[12px] first:border-t-0"
          >
            <span className="font-medium">{row[0]}</span>
            <span className="num text-right text-muted">{row[1]}</span>
            <span className="num text-right font-semibold">{row[2]}</span>
          </div>
        ))}
      </div>
    </Panel>
  )
}

function LowStock() {
  const rows: Array<[string, number, string]> = [
    ['Metformin 500 mg', 18, 'bg-[#B98A2E]'],
    ['Amlodipine 5 mg', 9, 'bg-[#9B3A2D]'],
    ['ORS sachets', 24, 'bg-[#B98A2E]'],
  ]
  return (
    <Panel className="h-full p-4">
      <PanelTitle>Low stock</PanelTitle>
      <div className="mt-3 flex flex-col gap-3">
        {rows.map(([name, qty, color]) => (
          <div key={name}>
            <div className="flex justify-between text-[12px]">
              <span className="font-medium">{name}</span>
              <span className="num text-muted">{qty} left</span>
            </div>
            <div className="mt-1.5 h-1.5 rounded-full bg-paper">
              <div className={`h-1.5 rounded-full ${color}`} style={{ width: `${Math.min(qty * 3, 100)}%` }} />
            </div>
          </div>
        ))}
      </div>
    </Panel>
  )
}

function InventoryTable() {
  const rows: Array<[string, string, string, string, string, Tone]> = [
    ['Paracetamol 650 mg', 'PC2503', 'Mar 2027', '840', 'In stock', 'ok'],
    ['Metformin 500 mg', 'MF7716', 'Jan 2027', '96', 'Low', 'warn'],
    ['Cetirizine 10 mg', 'CZ2417', 'Dec 2026', '220', 'Expiring', 'risk'],
    ['Pantoprazole 40 mg', 'PN8820', 'Dec 2026', '312', 'Expiring', 'warn'],
  ]
  return (
    <Panel className="h-full p-4">
      <PanelTitle right={<span className="text-[10.5px] text-muted">Batch-wise</span>}>Inventory</PanelTitle>
      <div className="mt-2">
        {rows.map((row) => (
          <div
            key={row[1]}
            className="grid grid-cols-[1.5fr_70px_76px_44px_74px] items-center gap-2 border-t border-line py-2 text-[12px] first:border-t-0"
          >
            <span className="font-medium">{row[0]}</span>
            <span className="text-muted">{row[1]}</span>
            <span className="text-muted">{row[2]}</span>
            <span className="num text-right font-semibold">{row[3]}</span>
            <span className="text-right">
              <Chip tone={row[5]}>{row[4]}</Chip>
            </span>
          </div>
        ))}
      </div>
    </Panel>
  )
}

function RecentPurchases() {
  const rows = [
    ['Sai Distributors', 'Today', '₹46,820'],
    ['Metro Pharma Supply', 'Yesterday', '₹28,140'],
    ['Lakshmi Agencies', '2 days ago', '₹12,975'],
  ]
  return (
    <Panel className="h-full p-4">
      <PanelTitle>Recent purchases</PanelTitle>
      <div className="mt-2">
        {rows.map((row) => (
          <div key={row[0]} className="flex items-center justify-between border-t border-line py-2.5 first:border-t-0">
            <div>
              <div className="text-[12px] font-medium">{row[0]}</div>
              <div className="text-[10.5px] text-muted">{row[1]}</div>
            </div>
            <span className="num text-[12px] font-semibold">{row[2]}</span>
          </div>
        ))}
      </div>
    </Panel>
  )
}

export function DashboardMock({
  variant,
  activeModule: controlledModule,
  onModuleChange,
}: {
  variant: 'hero' | 'full'
  activeModule?: ShowcaseModule
  onModuleChange?: (module: ShowcaseModule) => void
}) {
  const full = variant === 'full'
  const width = full ? 1200 : 1120
  const height = full ? 740 : 660
  const sideWidth = full ? 196 : 188
  const [period, setPeriod] = useState<PeriodKey>('Today')
  const [localModule, setLocalModule] = useState<ShowcaseModule>('Dashboard')
  const module = full ? (controlledModule ?? localModule) : 'Dashboard'
  const setModule = (next: ShowcaseModule) => {
    setLocalModule(next)
    onModuleChange?.(next)
  }

  const data = periodData[period]

  return (
    <Window
      className="select-none"
      label={`Mediverse · ${module}`}
      rightSlot={
        <span className="rounded-full bg-forest/10 px-2 py-0.5 text-[10px] font-semibold text-forest">
          Interactive
        </span>
      }
    >
      <div className="flex bg-ivory" style={{ width, height: height - 36 }}>
        <Sidebar active={module} width={sideWidth} onSelect={full ? setModule : undefined} />
        <div className="flex min-w-0 flex-1 flex-col gap-3 p-6">
          {module === 'Dashboard' ? (
            <>
              <div className="flex items-center justify-between">
                <div>
                  <div className="text-[17px] font-semibold tracking-tight">Good morning</div>
                  <div className="text-[11.5px] text-muted">{data.subtitle}</div>
                </div>
                <div className="flex items-center gap-2">
                  <Chip>Sample data</Chip>
                  <div className="flex rounded-lg border border-line bg-white p-0.5 text-[11.5px]">
                    {(['Today', '7 Days', 'This Month'] as const).map((key) => {
                      const on = period === key
                      return (
                        <button
                          key={key}
                          type="button"
                          onClick={() => setPeriod(key)}
                          className={`rounded-md px-3 py-1 transition ${
                            on ? 'bg-forest font-semibold text-ivory' : 'text-muted hover:text-ink'
                          }`}
                        >
                          {key}
                        </button>
                      )
                    })}
                  </div>
                </div>
              </div>

              <div className={`grid gap-3 ${full ? 'grid-cols-5' : 'grid-cols-4'}`}>
                <Kpi label="Sales" value={data.sales} note={data.salesNote} />
                <Kpi label="Gross profit" value={data.profit} note={data.profitNote} />
                {full ? <Kpi label="Purchases" value={data.purchases} note={data.purchasesNote} tone="neutral" /> : null}
                <Kpi label="Bills" value={data.bills} note={data.billsNote} tone="neutral" />
                <Kpi label="Total due" value={data.due} note={data.dueNote} tone="warn" />
              </div>

              <div
                className="grid min-h-0 flex-none gap-3"
                style={{ gridTemplateColumns: full ? '1fr 352px' : '1fr 312px', height: full ? 250 : 214 }}
              >
                <Panel className="flex flex-col p-4">
                  <PanelTitle
                    right={
                      <span className="flex items-center gap-3 text-[10.5px] text-muted">
                        <span className="flex items-center gap-1.5">
                          <i className="h-1.5 w-3 rounded-full bg-forest" /> Sales
                        </span>
                        {full ? (
                          <span className="flex items-center gap-1.5">
                            <i className="h-1.5 w-3 rounded-full bg-sage" /> Purchases
                          </span>
                        ) : null}
                      </span>
                    }
                  >
                    {full ? `Sales and purchases · ${period.toLowerCase()}` : `Sales · ${period.toLowerCase()}`}
                  </PanelTitle>
                  <div className="mt-3 min-h-0 flex-1">
                    {full ? (
                      <AreaLine
                        key={period}
                        values={data.salesSeries}
                        secondary={data.purchaseSeries}
                        width={600}
                        height={170}
                        delay={0.05}
                      />
                    ) : (
                      <Bars key={period} values={data.bars} height={140} highlight={13} gap={8} delay={0.05} />
                    )}
                  </div>
                </Panel>
                <ExpiryList />
              </div>

              <div className="grid flex-1 gap-3" style={{ gridTemplateColumns: full ? '1fr 352px' : '1fr 312px' }}>
                {full ? <InventoryTable /> : <TopProducts rows={data.topProducts} />}
                {full ? <RecentPurchases /> : <LowStock />}
              </div>
            </>
          ) : (
            <ShowcaseModuleView module={module} />
          )}
        </div>
      </div>
    </Window>
  )
}

function ShowcaseModuleView({ module }: { module: Exclude<ShowcaseModule, 'Dashboard'> }) {
  return (
    <div className="flex h-full flex-col gap-3">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-[17px] font-semibold tracking-tight">{module} workspace</div>
          <div className="text-[11.5px] text-muted">Connected to the same live branch stock and ledger</div>
        </div>
        <Chip tone="ok">Live module preview</Chip>
      </div>
      <div className="flex flex-1 items-center justify-center rounded-2xl border border-line bg-paper/60 p-6">
        <div className="w-full max-w-[680px]">
          {module === 'Billing' ? <BillingCanvas /> : null}
          {module === 'Inventory' ? <InventoryCanvas /> : null}
          {module === 'Purchases' ? <PurchaseCanvas /> : null}
          {module === 'Reports' ? <AnalyticsCanvas /> : null}
        </div>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* Interactive Billing (Voice + Barcode + Live Totals)                 */
/* ------------------------------------------------------------------ */

type BillLine = {
  id: string
  name: string
  qty: number
  rate: number
  voiceAdded?: boolean
}

const initialBillLines: BillLine[] = [
  { id: 'para', name: 'Paracetamol 650 mg', qty: 2, rate: 32.0 },
  { id: 'cet', name: 'Cetirizine 10 mg', qty: 1, rate: 28.5 },
  { id: 'azith', name: 'Azithromycin 500 mg', qty: 1, rate: 118.0 },
]

const voicePresets = [
  {
    lang: 'English',
    spoken: '"Add 2 strips of Dolo 650 and 1 strip of Pan 40"',
    items: [
      { id: 'dolo', name: 'Dolo 650 Tablet', qty: 2, rate: 33.8, voiceAdded: true },
      { id: 'pan40', name: 'Pan 40 Tablet', qty: 1, rate: 155.0, voiceAdded: true },
    ],
  },
  {
    lang: 'Hinglish',
    spoken: '"Dolo 650 ke 2 strip aur Pan 40 ka 1 strip chahiye"',
    items: [
      { id: 'dolo', name: 'Dolo 650 Tablet', qty: 2, rate: 33.8, voiceAdded: true },
      { id: 'pan40', name: 'Pan 40 Tablet', qty: 1, rate: 155.0, voiceAdded: true },
    ],
  },
]

function BillingCanvas() {
  const [lines, setLines] = useState<BillLine[]>(initialBillLines)
  const [mode, setMode] = useState<string>('UPI')
  const [voiceOpen, setVoiceOpen] = useState(false)
  const [voiceIndex, setVoiceIndex] = useState(0)
  const [voiceMatched, setVoiceMatched] = useState(false)
  const [savedState, setSavedState] = useState<'idle' | 'held' | 'saved'>('idle')

  const updateQty = (id: string, delta: number) => {
    setSavedState('idle')
    setLines((prev) =>
      prev
        .map((item) => (item.id === id ? { ...item, qty: Math.max(1, item.qty + delta) } : item))
        .slice(0, 5),
    )
  }

  const runVoiceSample = () => {
    setSavedState('idle')
    const preset = voicePresets[voiceIndex]
    setLines((prev) => {
      const existingIds = new Set(prev.map((l) => l.id))
      const merged = [...prev]
      for (const item of preset.items) {
        if (!existingIds.has(item.id)) merged.push(item)
      }
      return merged.slice(0, 5)
    })
    setVoiceMatched(true)
  }

  const subtotal = lines.reduce((sum, item) => sum + item.qty * item.rate, 0)
  const discount = Number((subtotal * 0.05).toFixed(2))
  const gst = Number(((subtotal - discount) * 0.05).toFixed(2))
  const total = subtotal - discount + gst
  const modes = ['Cash', 'UPI', 'Card', 'Split', 'Due']

  return (
    <div className="flex bg-ivory" style={{ minHeight: 404 }}>
      <div className="flex min-w-0 flex-1 flex-col gap-2.5 p-4">
        <div className="flex items-center gap-2">
          <div className="flex flex-1 items-center gap-2 rounded-xl border border-line bg-white px-3 py-2 text-[11.5px] text-muted">
            <ScanLine size={14} className="text-forest" />
            <span className="truncate">Scan barcode or search medicine</span>
            <span className="ml-auto rounded-md bg-paper px-1.5 py-0.5 text-[10px] font-semibold">F2</span>
          </div>
          <button
            type="button"
            onClick={() => setVoiceOpen((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-[11.5px] font-semibold transition ${
              voiceOpen
                ? 'border-forest bg-forest text-ivory shadow-soft'
                : 'border-forest/25 bg-mist/70 text-forest hover:bg-mist'
            }`}
          >
            <Mic size={13} />
            Voice
          </button>
        </div>

        <AnimatePresence initial={false}>
          {voiceOpen ? (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              className="overflow-hidden"
            >
              <div className="rounded-xl border border-forest/25 bg-mist/60 p-2.5 text-[11px]">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 font-semibold text-forest">
                    <span className="pulse-dot h-2 w-2 rounded-full bg-forest" />
                    Offline Voice STT
                  </div>
                  <div className="flex gap-1">
                    {voicePresets.map((preset, idx) => (
                      <button
                        key={preset.lang}
                        type="button"
                        onClick={() => {
                          setVoiceIndex(idx)
                          setVoiceMatched(false)
                        }}
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold transition ${
                          voiceIndex === idx ? 'bg-forest text-ivory' : 'bg-white text-muted'
                        }`}
                      >
                        {preset.lang}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="mt-1.5 flex items-center justify-between gap-2">
                  <span className="truncate italic text-ink/80">{voicePresets[voiceIndex].spoken}</span>
                  <button
                    type="button"
                    onClick={runVoiceSample}
                    className="shrink-0 rounded-lg bg-forest px-2.5 py-1 text-[10.5px] font-semibold text-ivory hover:bg-deep"
                  >
                    {voiceMatched ? 'Matched to cart' : 'Parse & add'}
                  </button>
                </div>
              </div>
            </motion.div>
          ) : null}
        </AnimatePresence>

        <Panel className="flex-1 p-3">
          <div className="grid grid-cols-[1fr_54px_48px_56px] gap-2 pb-1.5 text-[10.5px] font-semibold text-muted">
            <span>Item</span>
            <span className="text-center">Qty</span>
            <span className="text-right">Rate</span>
            <span className="text-right">Amount</span>
          </div>
          <div className="divide-y divide-line">
            {lines.map((line) => (
              <div
                key={line.id}
                className={`grid grid-cols-[1fr_54px_48px_56px] items-center gap-2 py-2 text-[11.5px] ${
                  line.voiceAdded ? 'rounded-md bg-mist/45 px-1' : ''
                }`}
              >
                <span className="flex items-center gap-1.5 truncate font-medium">
                  <span className="truncate">{line.name}</span>
                  {line.voiceAdded ? (
                    <span className="rounded bg-forest/15 px-1 py-0.2 text-[9px] font-semibold text-forest">Voice</span>
                  ) : null}
                </span>
                <span className="flex items-center justify-center gap-1">
                  <button
                    type="button"
                    aria-label={`Decrease ${line.name}`}
                    onClick={() => updateQty(line.id, -1)}
                    className="grid h-4 w-4 place-items-center rounded bg-paper text-ink hover:bg-mist"
                  >
                    <Minus size={9} />
                  </button>
                  <span className="num w-3 text-center font-semibold">{line.qty}</span>
                  <button
                    type="button"
                    aria-label={`Increase ${line.name}`}
                    onClick={() => updateQty(line.id, 1)}
                    className="grid h-4 w-4 place-items-center rounded bg-paper text-ink hover:bg-mist"
                  >
                    <Plus size={9} />
                  </button>
                </span>
                <span className="num text-right text-muted">{line.rate.toFixed(2)}</span>
                <span className="num text-right font-semibold">{(line.qty * line.rate).toFixed(2)}</span>
              </div>
            ))}
          </div>
        </Panel>

        <div className="flex gap-1.5">
          {modes.map((item) => (
            <button
              key={item}
              type="button"
              onClick={() => setMode(item)}
              className={`flex-1 rounded-lg border py-1.5 text-center text-[11.5px] font-medium transition ${
                mode === item ? 'border-forest bg-forest text-ivory' : 'border-line bg-white text-muted hover:text-ink'
              }`}
            >
              {item}
            </button>
          ))}
        </div>
      </div>

      <div className="flex w-[188px] shrink-0 flex-col border-l border-line bg-white p-4">
        <div className="text-[10.5px] text-muted">Customer</div>
        <div className="text-[12.5px] font-semibold">Walk-in customer</div>
        <div className="mt-4 flex flex-col gap-2 text-[12px]">
          <Row label="Subtotal" value={subtotal.toFixed(2)} />
          <Row label="Discount (5%)" value={`−${discount.toFixed(2)}`} />
          <Row label="GST 5%" value={gst.toFixed(2)} />
        </div>
        <div className="mt-3 border-t border-line pt-3">
          <div className="text-[10.5px] text-muted">Total payable ({mode})</div>
          <div className="num text-[27px] font-semibold leading-tight tracking-tight">₹{total.toFixed(2)}</div>
        </div>
        <div className="mt-auto flex flex-col gap-2">
          <button
            type="button"
            onClick={() => setSavedState('held')}
            className="rounded-lg border border-line py-2 text-center text-[12px] font-semibold text-muted transition hover:border-forest hover:text-forest"
          >
            {savedState === 'held' ? 'Bill held ✓' : 'Hold bill'}
          </button>
          <button
            type="button"
            onClick={() => setSavedState('saved')}
            className="rounded-lg bg-forest py-2.5 text-center text-[12px] font-semibold text-ivory transition hover:bg-deep"
          >
            {savedState === 'saved' ? 'Invoice printed ✓' : 'Save and print'}
          </button>
        </div>
      </div>
    </div>
  )
}

export function BillingMock() {
  return (
    <Window className="select-none" label="Mediverse · Billing">
      <div style={{ width: 560, height: 404 }}>
        <BillingCanvas />
      </div>
    </Window>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between">
      <span className="text-muted">{label}</span>
      <span className="num font-medium">{value}</span>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* Interactive Inventory                                               */
/* ------------------------------------------------------------------ */

type InvTab = 'All batches' | 'Low stock' | 'Expiring' | 'Dead stock'

const inventoryRows: Array<{
  name: string
  batch: string
  expiry: string
  pct: number
  qty: string
  tone: Tone
  tags: InvTab[]
}> = [
  { name: 'Paracetamol 650 mg', batch: 'PC2503', expiry: 'Mar 2027', pct: 84, qty: '840', tone: 'ok', tags: ['All batches'] },
  { name: 'Metformin 500 mg', batch: 'MF7716', expiry: 'Jan 2027', pct: 18, qty: '96', tone: 'warn', tags: ['All batches', 'Low stock'] },
  { name: 'Cetirizine 10 mg', batch: 'CZ2417', expiry: 'Dec 2026', pct: 44, qty: '220', tone: 'risk', tags: ['All batches', 'Expiring'] },
  { name: 'Pantoprazole 40 mg', batch: 'PN8820', expiry: 'Dec 2026', pct: 62, qty: '312', tone: 'warn', tags: ['All batches', 'Expiring'] },
  { name: 'Amlodipine 5 mg', batch: 'AM3092', expiry: 'Aug 2027', pct: 9, qty: '48', tone: 'risk', tags: ['All batches', 'Low stock'] },
  { name: 'Calcium D3 Syrup', batch: 'CD1044', expiry: 'May 2027', pct: 56, qty: '72', tone: 'neutral', tags: ['All batches', 'Dead stock'] },
]

function InventoryCanvas() {
  const [tab, setTab] = useState<InvTab>('All batches')
  const [query, setQuery] = useState('')
  const labels: Record<Tone, string> = { ok: 'Healthy', warn: 'Watch', risk: 'Act now', neutral: 'Slow' }

  const visible = inventoryRows.filter((row) => {
    const tabOk = row.tags.includes(tab)
    const q = query.trim().toLowerCase()
    const queryOk = !q || row.name.toLowerCase().includes(q) || row.batch.toLowerCase().includes(q)
    return tabOk && queryOk
  })

  return (
    <div className="flex flex-col bg-ivory p-4" style={{ minHeight: 404 }}>
      <div className="flex items-center gap-1.5 text-[11px]">
        {(['All batches', 'Low stock', 'Expiring', 'Dead stock'] as const).map((item) => (
          <button
            key={item}
            type="button"
            onClick={() => setTab(item)}
            className={`rounded-full px-2.5 py-1.5 font-medium transition ${
              tab === item ? 'bg-forest text-ivory' : 'bg-white text-muted ring-1 ring-line hover:text-ink'
            }`}
          >
            {item}
          </button>
        ))}
        <label className="ml-auto flex items-center gap-1.5 rounded-full bg-white px-2.5 py-1.5 text-muted ring-1 ring-line focus-within:ring-forest">
          <Search size={12} />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter..."
            className="w-16 bg-transparent text-[11px] text-ink outline-none placeholder:text-muted/70"
          />
        </label>
      </div>
      <Panel className="mt-3 flex-1 p-3">
        <div className="grid grid-cols-[1.5fr_60px_70px_1fr_72px] gap-2 pb-2 text-[10.5px] font-semibold text-muted">
          <span>Medicine</span>
          <span>Batch</span>
          <span>Expiry</span>
          <span>Stock level</span>
          <span className="text-right">Status</span>
        </div>
        {visible.map((row, index) => (
          <div key={row.batch} className="grid grid-cols-[1.5fr_60px_70px_1fr_72px] items-center gap-2 border-t border-line py-2 text-[12px]">
            <span className="truncate font-medium">{row.name}</span>
            <span className="text-muted">{row.batch}</span>
            <span className="text-muted">{row.expiry}</span>
            <span className="flex items-center gap-2">
              <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-paper">
                <motion.span
                  className={`block h-1.5 rounded-full ${
                    row.tone === 'ok'
                      ? 'bg-forest'
                      : row.tone === 'warn'
                        ? 'bg-[#B98A2E]'
                        : row.tone === 'risk'
                          ? 'bg-[#9B3A2D]'
                          : 'bg-muted/60'
                  }`}
                  style={{ width: `${row.pct}%`, transformOrigin: 'left' }}
                  initial={{ scaleX: 0 }}
                  animate={{ scaleX: 1 }}
                  transition={{ duration: 0.55, delay: index * 0.04, ease: [0.22, 1, 0.36, 1] }}
                />
              </span>
              <span className="num w-7 text-right text-[11px] text-muted">{row.qty}</span>
            </span>
            <span className="text-right">
              <Chip tone={row.tone}>{labels[row.tone]}</Chip>
            </span>
          </div>
        ))}
        {visible.length === 0 ? (
          <div className="py-10 text-center text-[12px] text-muted">No matching batches in {tab.toLowerCase()}.</div>
        ) : null}
      </Panel>
      <div className="mt-3 flex items-center justify-between rounded-xl bg-forest px-4 py-3 text-ivory">
        <span className="text-[12px]">Oldest expiry is sold first when you bill</span>
        <span className="rounded-full bg-ivory/15 px-2.5 py-1 text-[10.5px] font-semibold">First expiry, first out</span>
      </div>
    </div>
  )
}

export function InventoryMock() {
  return (
    <Window className="select-none" label="Mediverse · Inventory">
      <div style={{ width: 560, height: 404 }}>
        <InventoryCanvas />
      </div>
    </Window>
  )
}

/* ------------------------------------------------------------------ */
/* Interactive Smart Purchasing                                        */
/* ------------------------------------------------------------------ */

function PurchaseCanvas() {
  const [verified, setVerified] = useState(false)
  const [saved, setSaved] = useState(false)
  const [scanTick, setScanTick] = useState(0)

  const rows: Array<[string, string, string, string, string, boolean]> = [
    ['Paracetamol 650 mg', 'PC2511', '03/28', '200', '21.40', false],
    ['Pantoprazole 40 mg', 'PN9034', '09/27', '120', '49.80', false],
    ['Metformin 500 mg', 'MF8120', '11/27', '300', '14.15', true],
    ['Cetirizine 10 mg', 'CZ2602', '05/28', '150', '18.90', false],
  ]

  return (
    <div className="flex gap-3 bg-ivory p-4" style={{ minHeight: 404 }}>
      <div
        key={scanTick}
        className="relative w-[148px] shrink-0 overflow-hidden rounded-xl border border-line bg-white p-3 shadow-soft"
      >
        <div className="flex items-center justify-between">
          <div className="text-[9px] font-bold tracking-wide text-muted">TAX INVOICE</div>
          <button
            type="button"
            onClick={() => {
              setScanTick((t) => t + 1)
              setSaved(false)
            }}
            aria-label="Re-scan invoice"
            className="text-forest hover:text-deep"
          >
            <RefreshCw size={11} />
          </button>
        </div>
        <div className="mt-2 space-y-1.5">
          {[90, 70, 84, 60, 78, 66, 88, 54, 72, 80, 58, 76, 64, 70].map((w, i) => (
            <div key={i} className="h-1.5 rounded-full bg-paper" style={{ width: `${w}%` }} />
          ))}
        </div>
        <div className="scan-beam absolute inset-x-0 top-6 h-10 bg-gradient-to-b from-forest/0 via-forest/25 to-forest/0" />
        <div className="absolute inset-x-3 bottom-3 flex items-center gap-1.5 rounded-md bg-forest px-2 py-1.5 text-[10px] font-semibold text-ivory">
          <ScanLine size={12} /> {verified ? '4 lines matched' : 'Reading bill'}
        </div>
      </div>

      <div className="flex min-w-0 flex-1 flex-col gap-3">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-[10.5px] text-muted">Supplier invoice</div>
            <div className="text-[13px] font-semibold">INV/2611/0487</div>
          </div>
          <Chip tone="ok">Supplier matched</Chip>
        </div>

        <Panel className="p-3">
          <div className="grid grid-cols-[1fr_52px_42px_40px_44px] gap-1.5 pb-2 text-[10px] font-semibold text-muted">
            <span>Item</span>
            <span>Batch</span>
            <span>Exp</span>
            <span className="text-right">Qty</span>
            <span className="text-right">Rate</span>
          </div>
          {rows.map((row) => {
            const flagged = row[5] && !verified
            return (
              <div
                key={row[1]}
                onClick={() => {
                  if (row[5]) {
                    setVerified((v) => !v)
                    setSaved(false)
                  }
                }}
                className={`grid grid-cols-[1fr_52px_42px_40px_44px] items-center gap-1.5 border-t border-line py-2 text-[11px] transition ${
                  row[5] ? 'cursor-pointer' : ''
                } ${flagged ? 'rounded-md bg-[#F6DCD7]/65 px-1' : row[5] && verified ? 'rounded-md bg-mist/60 px-1' : ''}`}
              >
                <span className="truncate font-medium">{row[0]}</span>
                <span className="text-muted">{row[1]}</span>
                <span className="text-muted">{row[2]}</span>
                <span className="num text-right">{row[3]}</span>
                <span className={`num text-right ${flagged ? 'font-semibold text-[#9B3A2D]' : row[5] ? 'font-semibold text-forest' : ''}`}>
                  {row[4]}
                </span>
              </div>
            )
          })}
        </Panel>

        {!verified ? (
          <button
            type="button"
            onClick={() => setVerified(true)}
            className="flex items-start gap-2 rounded-xl border border-[#E8C9C2] bg-[#FBEFEC] p-3 text-left text-[11px] leading-snug text-[#7C3126] transition hover:bg-[#F6DCD7]/80"
          >
            <TriangleAlert size={14} className="mt-0.5 shrink-0" />
            <span>
              One rate looks unusual. <strong>Click here to verify ₹14.15</strong> against the paper bill.
            </span>
          </button>
        ) : (
          <div className="flex items-center gap-2 rounded-xl border border-forest/20 bg-mist/70 p-3 text-[11px] font-medium text-forest">
            <Check size={14} className="shrink-0" />
            All 4 line items verified. Batches & supplier ledger ready to update.
          </div>
        )}

        <div className="mt-auto flex gap-2">
          <button
            type="button"
            onClick={() => {
              setVerified(false)
              setSaved(false)
            }}
            className="flex-1 rounded-lg border border-line bg-white py-2.5 text-center text-[12px] font-semibold text-muted hover:text-ink"
          >
            Reset review
          </button>
          <button
            type="button"
            onClick={() => {
              setVerified(true)
              setSaved(true)
            }}
            className="flex-1 rounded-lg bg-forest py-2.5 text-center text-[12px] font-semibold text-ivory transition hover:bg-deep"
          >
            {saved ? 'Stock updated ✓' : 'Save purchase'}
          </button>
        </div>
      </div>
    </div>
  )
}

export function PurchaseMock() {
  return (
    <Window className="select-none" label="Mediverse · Purchases">
      <div style={{ width: 560, height: 404 }}>
        <PurchaseCanvas />
      </div>
    </Window>
  )
}

/* ------------------------------------------------------------------ */
/* Interactive Analytics                                               */
/* ------------------------------------------------------------------ */

type AnalyticsRange = 'This month' | 'Last quarter' | 'Full year'

const analyticsSets: Record<
  AnalyticsRange,
  {
    stats: Array<[string, string, string, Tone]>
    primary: number[]
    secondary: number[]
    products: Array<[string, number, string]>
  }
> = {
  'This month': {
    stats: [
      ['Net revenue', '₹8,42,300', '+9.6%', 'ok'],
      ['Gross profit', '₹1,38,900', '+7.2%', 'ok'],
      ['Margin', '16.5%', 'vs 16.9%', 'warn'],
    ],
    primary: [48, 56, 52, 64, 70, 66, 78, 84, 80, 92, 98, 94, 108, 116],
    secondary: [66, 60, 74, 64, 82, 68, 70, 88, 66, 78, 92, 70, 80, 74],
    products: [
      ['Pantoprazole 40 mg', 100, '₹50,912'],
      ['Paracetamol 650 mg', 78, '₹39,680'],
      ['Metformin 500 mg', 36, '₹14,310'],
    ],
  },
  'Last quarter': {
    stats: [
      ['Net revenue', '₹24,86,100', '+12.1%', 'ok'],
      ['Gross profit', '₹4,22,640', '+14.0%', 'ok'],
      ['Margin', '17.0%', '+0.3%', 'ok'],
    ],
    primary: [54, 62, 68, 66, 74, 82, 80, 88, 94, 96, 104, 112, 118, 126],
    secondary: [52, 58, 54, 62, 68, 64, 70, 76, 72, 82, 84, 88, 92, 96],
    products: [
      ['Pantoprazole 40 mg', 100, '₹1,48,200'],
      ['Paracetamol 650 mg', 84, '₹1,24,480'],
      ['Azithromycin 500 mg', 58, '₹85,900'],
    ],
  },
  'Full year': {
    stats: [
      ['Net revenue', '₹96,40,800', '+18.4%', 'ok'],
      ['Gross profit', '₹16,87,140', '+19.2%', 'ok'],
      ['Margin', '17.5%', '+0.6%', 'ok'],
    ],
    primary: [44, 52, 60, 66, 72, 78, 86, 92, 98, 108, 114, 122, 130, 142],
    secondary: [40, 46, 52, 56, 60, 64, 68, 72, 78, 84, 88, 92, 96, 102],
    products: [
      ['Paracetamol 650 mg', 100, '₹5,18,400'],
      ['Pantoprazole 40 mg', 92, '₹4,76,920'],
      ['Metformin 500 mg', 64, '₹3,31,700'],
    ],
  },
}

function AnalyticsCanvas() {
  const [range, setRange] = useState<AnalyticsRange>('This month')
  const current = analyticsSets[range]

  return (
    <div className="bg-ivory p-4" style={{ minHeight: 404 }}>
      <div className="grid grid-cols-3 gap-3">
        {current.stats.map(([label, value, delta, tone]) => (
          <Panel key={label} className="p-3">
            <div className="text-[11px] text-muted">{label}</div>
            <div className="mt-0.5 flex items-baseline justify-between gap-2">
              <span className="num text-[19px] font-semibold leading-tight tracking-tight">{value}</span>
              <Chip tone={tone}>{delta}</Chip>
            </div>
          </Panel>
        ))}
      </div>
      <Panel className="mt-3 p-3">
        <PanelTitle
          right={
            <div className="flex gap-1 rounded-full bg-paper p-0.5 text-[10px]">
              {(['This month', 'Last quarter', 'Full year'] as const).map((item) => (
                <button
                  key={item}
                  type="button"
                  onClick={() => setRange(item)}
                  className={`rounded-full px-2 py-0.5 font-semibold transition ${
                    range === item ? 'bg-forest text-ivory' : 'text-muted hover:text-ink'
                  }`}
                >
                  {item}
                </button>
              ))}
            </div>
          }
        >
          Revenue against previous period
        </PanelTitle>
        <div className="mt-2" style={{ height: 100 }}>
          <AreaLine key={range} values={current.primary} secondary={current.secondary} width={500} height={100} delay={0.05} />
        </div>
      </Panel>
      <Panel className="mt-3 p-3">
        <PanelTitle>Best sellers</PanelTitle>
        <div className="mt-2 flex flex-col gap-2">
          {current.products.map(([name, pct, amount], index) => (
            <div key={name} className="grid grid-cols-[132px_1fr_70px] items-center gap-3 text-[11.5px]">
              <span className="truncate font-medium">{name}</span>
              <span className="h-1.5 overflow-hidden rounded-full bg-paper">
                <motion.span
                  key={`${range}-${name}`}
                  className="block h-1.5 rounded-full bg-forest"
                  style={{ width: `${pct}%`, transformOrigin: 'left' }}
                  initial={{ scaleX: 0 }}
                  animate={{ scaleX: 1 }}
                  transition={{ duration: 0.65, delay: index * 0.06, ease: [0.22, 1, 0.36, 1] }}
                />
              </span>
              <span className="num text-right font-semibold">{amount}</span>
            </div>
          ))}
        </div>
      </Panel>
    </div>
  )
}

export function AnalyticsMock() {
  return (
    <Window className="select-none" label="Mediverse · Reports">
      <div style={{ width: 560, height: 404 }}>
        <AnalyticsCanvas />
      </div>
    </Window>
  )
}

/* ------------------------------------------------------------------ */
/* Interactive Storefront                                              */
/* ------------------------------------------------------------------ */

export function StoreMock() {
  const [fulfillment, setFulfillment] = useState<'delivery' | 'pickup'>('delivery')
  const [bagCount, setBagCount] = useState(1)
  const items: Array<[string, string, string]> = [
    ['Paracetamol 650 mg', 'Strip of 15', '₹32.00'],
    ['Cetirizine 10 mg', 'Strip of 10', '₹28.50'],
    ['ORS sachets', 'Pack of 5', '₹45.00'],
  ]
  return (
    <Window
      className="select-none"
      label="yourpharmacy.com"
      rightSlot={
        <span className="inline-flex items-center gap-1 rounded-full bg-forest/10 px-2 py-0.5 text-[10px] font-semibold text-forest">
          <ShoppingBag size={10} /> {bagCount}
        </span>
      }
    >
      <div className="bg-white" style={{ width: 560, height: 404 }}>
        <div className="flex items-center justify-between border-b border-line px-5 py-3">
          <div className="flex items-center gap-2 text-[13px] font-semibold">
            <Store size={16} className="text-forest" /> Lotus Medical Store
          </div>
          <div className="flex gap-4 text-[11.5px] text-muted">
            <span>Medicines</span>
            <span>Offers</span>
            <span>Contact</span>
          </div>
        </div>
        <div className="mx-5 mt-4 rounded-2xl bg-forest p-5 text-ivory">
          <div className="display text-[28px] leading-[1.05]">Your neighbourhood pharmacy, now online.</div>
          <div className="mt-2 text-[11.5px] text-ivory/75">
            {fulfillment === 'delivery'
              ? 'Same-day local delivery synced with live counter stock.'
              : 'Order ahead online and pick up at the counter in 15 mins.'}
          </div>
          <div className="mt-3 flex gap-2 text-[11px] font-semibold">
            <button
              type="button"
              onClick={() => setFulfillment('delivery')}
              className={`rounded-full px-3 py-1.5 transition ${
                fulfillment === 'delivery' ? 'bg-ivory text-deep' : 'border border-ivory/30 text-ivory hover:border-ivory/70'
              }`}
            >
              Home delivery
            </button>
            <button
              type="button"
              onClick={() => setFulfillment('pickup')}
              className={`rounded-full px-3 py-1.5 transition ${
                fulfillment === 'pickup' ? 'bg-ivory text-deep' : 'border border-ivory/30 text-ivory hover:border-ivory/70'
              }`}
            >
              Store pickup
            </button>
          </div>
        </div>
        <div className="mt-4 grid grid-cols-3 gap-3 px-5">
          {items.map((item) => (
            <div key={item[0]} className="rounded-xl border border-line p-3">
              <div className="grid h-14 place-items-center rounded-lg bg-mist">
                <Package size={20} className="text-forest" />
              </div>
              <div className="mt-2 text-[11.5px] font-semibold leading-tight">{item[0]}</div>
              <div className="text-[10px] text-muted">{item[1]}</div>
              <div className="mt-2 flex items-center justify-between">
                <span className="num text-[12px] font-semibold">{item[2]}</span>
                <button
                  type="button"
                  aria-label={`Add ${item[0]}`}
                  onClick={() => setBagCount((c) => c + 1)}
                  className="grid h-6 w-6 place-items-center rounded-full bg-forest text-ivory transition hover:bg-deep active:scale-95"
                >
                  <Plus size={13} />
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>
    </Window>
  )
}

/* ------------------------------------------------------------------ */
/* Interactive Automation                                              */
/* ------------------------------------------------------------------ */

export function AutomationMock() {
  const [tab, setTab] = useState<'outstanding' | 'automation'>('outstanding')
  const [sentAnita, setSentAnita] = useState(false)
  const [rules, setRules] = useState({
    credit: true,
    whatsapp: true,
    pdf: true,
    expiry: true,
  })

  const rows: Array<{ name: string; due: string; age: string; tone: Tone; status: string; canSend?: boolean }> = [
    { name: 'Rajesh Traders', due: '₹12,400 due', age: '31-60 days', tone: 'warn', status: 'Reminder sent' },
    {
      name: 'Anita Nursing Home',
      due: '₹8,950 due',
      age: '0-30 days',
      tone: 'ok',
      status: sentAnita ? 'Reminder sent' : 'Scheduled',
      canSend: true,
    },
    { name: 'Kulkarni Clinic', due: '₹21,300 due', age: '61-90 days', tone: 'risk', status: 'Reminder sent' },
  ]

  return (
    <Window className="select-none" label="Mediverse · Reminders">
      <div className="flex flex-col bg-ivory p-4" style={{ width: 560, height: 404 }}>
        <div className="flex items-center justify-between">
          <div className="flex gap-2 text-[11.5px]">
            <button
              type="button"
              onClick={() => setTab('outstanding')}
              className={`rounded-full px-3 py-1.5 font-medium transition ${
                tab === 'outstanding' ? 'bg-forest text-ivory' : 'bg-white text-muted ring-1 ring-line'
              }`}
            >
              Outstanding
            </button>
            <button
              type="button"
              onClick={() => setTab('automation')}
              className={`rounded-full px-3 py-1.5 font-medium transition ${
                tab === 'automation' ? 'bg-forest text-ivory' : 'bg-white text-muted ring-1 ring-line'
              }`}
            >
              Automation rules
            </button>
          </div>
          <span className="flex items-center gap-1.5 text-[11px] font-medium text-forest">
            <i className="pulse-dot h-1.5 w-1.5 rounded-full bg-forest" /> Auto-reminders on
          </span>
        </div>

        {tab === 'outstanding' ? (
          <>
            <Panel className="mt-3 p-3">
              {rows.map((row) => (
                <div key={row.name} className="flex items-center gap-3 border-t border-line py-2 first:border-t-0">
                  <span className="grid h-8 w-8 place-items-center rounded-full bg-mist text-forest">
                    <Mail size={14} />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="text-[12px] font-semibold">{row.name}</div>
                    <div className="num text-[10.5px] text-muted">{row.due}</div>
                  </div>
                  <Chip tone={row.tone}>{row.age}</Chip>
                  {row.canSend && !sentAnita ? (
                    <button
                      type="button"
                      onClick={() => setSentAnita(true)}
                      className="w-[88px] rounded-full bg-forest/10 px-2 py-1 text-[10.5px] font-semibold text-forest transition hover:bg-forest hover:text-ivory"
                    >
                      Send now
                    </button>
                  ) : (
                    <span className="flex w-[88px] items-center justify-end gap-1 text-[10.5px] text-muted">
                      <Check size={11} className="text-forest" /> {row.status}
                    </span>
                  )}
                </div>
              ))}
            </Panel>
            <div className="mt-3 grid grid-cols-2 gap-3">
              <Panel className="p-3">
                <div className="flex items-center gap-1.5 text-[11.5px] font-semibold">
                  <Bell size={13} className="text-forest" /> Expiry alert
                </div>
                <div className="mt-1.5 text-[11px] leading-snug text-muted">
                  3 batches expire within 60 days. Review them before they become losses.
                </div>
              </Panel>
              <Panel className="p-3">
                <div className="flex items-center gap-1.5 text-[11.5px] font-semibold">
                  <Mail size={13} className="text-forest" /> Email invoice
                </div>
                <div className="mt-1.5 text-[11px] leading-snug text-muted">
                  Send any bill to the customer as a PDF straight from the invoice screen.
                </div>
              </Panel>
            </div>
            <div className="mt-auto flex items-center justify-between rounded-xl bg-white px-4 py-3 ring-1 ring-line">
              <span className="text-[11.5px] text-muted">Reminders wait until the credit days you set have passed.</span>
              <button
                type="button"
                onClick={() => setTab('automation')}
                className="rounded-full bg-forest px-3 py-1 text-[10.5px] font-semibold text-ivory"
              >
                Configure
              </button>
            </div>
          </>
        ) : (
          <Panel className="mt-3 flex flex-1 flex-col justify-between p-4">
            <div className="space-y-3">
              {(
                [
                  ['credit', 'Credit payment reminders', 'Send gentle reminders once customer credit period ends'],
                  ['whatsapp', 'WhatsApp stock enquiries', 'Reply automatically with live branch stock & MRP'],
                  ['pdf', 'PDF invoice dispatch', 'Attach tax invoice PDF on customer email at save'],
                  ['expiry', '60-day expiry digest', 'Flag near-expiry batches before write-off'],
                ] as const
              ).map(([key, title, desc]) => {
                const on = rules[key]
                return (
                  <div key={key} className="flex items-center justify-between gap-4 border-b border-line pb-3 last:border-b-0 last:pb-0">
                    <div>
                      <div className="text-[12.5px] font-semibold">{title}</div>
                      <div className="text-[11px] text-muted">{desc}</div>
                    </div>
                    <button
                      type="button"
                      aria-pressed={on}
                      onClick={() => setRules((r) => ({ ...r, [key]: !r[key] }))}
                      className={`relative h-5 w-9 shrink-0 rounded-full transition ${on ? 'bg-forest' : 'bg-line'}`}
                    >
                      <span
                        className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow-sm transition-all ${
                          on ? 'left-[18px]' : 'left-0.5'
                        }`}
                      />
                    </button>
                  </div>
                )
              })}
            </div>
            <div className="flex items-center gap-2 rounded-xl bg-mist/60 px-3 py-2 text-[11px] text-forest">
              <Sparkles size={13} /> Every toggle runs safely on your configured schedule.
            </div>
          </Panel>
        )}
      </div>
    </Window>
  )
}

/* ------------------------------------------------------------------ */
/* Interactive Connected business pieces                               */
/* ------------------------------------------------------------------ */

export function PhoneStore() {
  const [mode, setMode] = useState<'delivery' | 'pickup'>('delivery')
  const [cart, setCart] = useState<{ count: number; total: number }>({ count: 1, total: 32.0 })
  const items: Array<[string, number, string]> = [
    ['Paracetamol 650 mg', 32.0, '₹32.00'],
    ['Cetirizine 10 mg', 28.5, '₹28.50'],
    ['ORS sachets', 45.0, '₹45.00'],
  ]
  return (
    <div className="relative mx-auto h-[500px] w-[250px] rounded-[38px] border-[7px] border-deep bg-deep shadow-float">
      <div className="absolute left-1/2 top-2 z-10 h-4 w-20 -translate-x-1/2 rounded-full bg-deep" />
      <div className="relative flex h-full flex-col overflow-hidden rounded-[30px] bg-white">
        <div className="bg-forest px-4 pb-4 pt-9 text-ivory">
          <div className="flex items-center gap-1.5 text-[12px] font-semibold">
            <Store size={14} /> Lotus Medical Store
          </div>
          <div className="display mt-3 text-[25px] leading-[1.05]">Medicines, delivered or ready to collect.</div>
        </div>
        <div className="flex gap-2 px-4 pt-3 text-[10.5px] font-semibold">
          <button
            type="button"
            onClick={() => setMode('delivery')}
            className={`rounded-full px-3 py-1 transition ${
              mode === 'delivery' ? 'bg-forest text-ivory' : 'bg-paper text-muted'
            }`}
          >
            Delivery
          </button>
          <button
            type="button"
            onClick={() => setMode('pickup')}
            className={`rounded-full px-3 py-1 transition ${
              mode === 'pickup' ? 'bg-forest text-ivory' : 'bg-paper text-muted'
            }`}
          >
            Pickup
          </button>
        </div>
        <div className="mt-3 flex flex-col gap-2 px-4">
          {items.map((item) => (
            <div key={item[0]} className="flex items-center gap-3 rounded-xl border border-line p-2.5">
              <span className="grid h-9 w-9 place-items-center rounded-lg bg-mist text-forest">
                <Package size={15} />
              </span>
              <div className="min-w-0 flex-1">
                <div className="truncate text-[11.5px] font-semibold">{item[0]}</div>
                <div className="num text-[11px] text-muted">{item[2]}</div>
              </div>
              <button
                type="button"
                aria-label={`Add ${item[0]} to mobile cart`}
                onClick={() => setCart((c) => ({ count: c.count + 1, total: c.total + item[1] }))}
                className="grid h-6 w-6 place-items-center rounded-full bg-forest text-ivory transition hover:bg-deep active:scale-95"
              >
                <Plus size={12} />
              </button>
            </div>
          ))}
        </div>
        <div className="mt-auto p-3">
          <div className="flex items-center justify-between rounded-2xl bg-deep px-3.5 py-2.5 text-[11px] text-ivory">
            <span className="font-medium">
              {cart.count} {cart.count === 1 ? 'item' : 'items'} · {mode === 'delivery' ? 'Delivery' : 'Pickup'}
            </span>
            <span className="num font-semibold text-sage">₹{cart.total.toFixed(2)}</span>
          </div>
        </div>
      </div>
    </div>
  )
}

const waQueries = [
  {
    prompt: 'pantoprazole 40, cetirizine 10',
    replies: [
      ['Pantoprazole 40 mg', 'In stock · ₹74.00'],
      ['Cetirizine 10 mg', 'Low stock · ₹28.50'],
    ],
  },
  {
    prompt: 'dolo 650',
    replies: [
      ['Dolo 650 Tablet', 'In stock (42 strips) · ₹33.80'],
      ['Paracetamol 650 mg', 'In stock · ₹32.00'],
    ],
  },
  {
    prompt: 'azithromycin 500',
    replies: [['Azithromycin 500 mg', 'In stock (18 strips) · ₹118.00']],
  },
]

export function WhatsAppMock() {
  const [selected, setSelected] = useState(0)
  const current = waQueries[selected]

  return (
    <div className="mx-auto w-full max-w-[340px] overflow-hidden rounded-[26px] border border-line bg-white shadow-float">
      <div className="flex items-center gap-3 bg-forest px-4 py-3 text-ivory">
        <span className="grid h-9 w-9 place-items-center rounded-full bg-ivory/15">
          <LogoMark size={22} />
        </span>
        <div>
          <div className="text-[13px] font-semibold">Lotus Medical Store</div>
          <div className="text-[10.5px] text-ivory/75">Instant WhatsApp stock replies</div>
        </div>
      </div>
      <div className="flex flex-col gap-2.5 bg-[#EEF1EA] p-4">
        <div className="max-w-[82%] self-end rounded-2xl rounded-br-md bg-[#DDE8D5] px-3.5 py-2.5 text-[12.5px]">
          {current.prompt}
        </div>
        <div className="max-w-[88%] self-start rounded-2xl rounded-bl-md bg-white px-3.5 py-2.5 text-[12.5px] leading-relaxed shadow-soft">
          {current.replies.map(([name, status], i) => (
            <div key={name} className={i > 0 ? 'mt-2' : ''}>
              <span className="font-semibold">{name}</span>
              <br />
              <span className="text-muted">{status}</span>
            </div>
          ))}
        </div>
      </div>
      <div className="flex flex-wrap gap-1.5 border-t border-line bg-white px-3 py-2.5">
        <span className="w-full text-[10px] font-semibold uppercase tracking-wider text-muted">Try an enquiry</span>
        {waQueries.map((item, idx) => (
          <button
            key={item.prompt}
            type="button"
            onClick={() => setSelected(idx)}
            className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
              selected === idx ? 'bg-forest text-ivory' : 'bg-paper text-muted hover:text-ink'
            }`}
          >
            {item.prompt}
          </button>
        ))}
      </div>
    </div>
  )
}
