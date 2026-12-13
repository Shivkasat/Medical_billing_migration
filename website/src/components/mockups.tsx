import { motion } from 'framer-motion'
import {
  BarChart3,
  Bell,
  BellRing,
  Check,
  Globe,
  LayoutDashboard,
  Mail,
  Package,
  Plus,
  Receipt,
  ScanLine,
  Search,
  Store,
  Truck,
  TriangleAlert,
} from 'lucide-react'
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
  label = 'Mediverese',
}: {
  children: ReactNode
  className?: string
  label?: string
}) {
  return (
    <div className={`overflow-hidden rounded-2xl border border-line bg-white shadow-float ${className}`}>
      <div className="flex h-9 items-center gap-2 border-b border-line bg-paper px-4">
        <span className="h-2.5 w-2.5 rounded-full bg-[#D8DCD3]" />
        <span className="h-2.5 w-2.5 rounded-full bg-[#D8DCD3]" />
        <span className="h-2.5 w-2.5 rounded-full bg-[#D8DCD3]" />
        <span className="mx-auto text-[11px] font-medium text-muted">{label}</span>
        <span className="w-10" />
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
/* Dashboard (hero + full showcase)                                    */
/* ------------------------------------------------------------------ */

const navItems = [
  { label: 'Dashboard', icon: LayoutDashboard },
  { label: 'Billing', icon: Receipt },
  { label: 'Inventory', icon: Package },
  { label: 'Purchases', icon: Truck },
  { label: 'Reports', icon: BarChart3 },
  { label: 'Reminders', icon: BellRing },
  { label: 'Website', icon: Globe },
]

function Sidebar({ active, width }: { active: string; width: number }) {
  return (
    <aside className="flex shrink-0 flex-col border-r border-line bg-paper/70 p-4" style={{ width }}>
      <div className="flex items-center gap-2 px-1 pb-4">
        <LogoMark size={22} />
        <span className="text-[11px] font-bold tracking-[0.2em]">Mediverese</span>
      </div>
      <nav className="flex flex-col gap-1">
        {navItems.map((item) => {
          const Icon = item.icon
          const on = item.label === active
          return (
            <div
              key={item.label}
              className={`flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[12.5px] ${
                on ? 'bg-white font-semibold text-forest shadow-soft' : 'text-muted'
              }`}
            >
              <Icon size={15} strokeWidth={on ? 2.2 : 1.8} />
              {item.label}
            </div>
          )
        })}
      </nav>
      <div className="mt-auto rounded-xl bg-forest p-3 text-ivory">
        <div className="text-[11px] font-semibold">Expiry watch</div>
        <div className="mt-0.5 text-[10.5px] leading-snug text-ivory/70">3 batches need attention this month.</div>
      </div>
    </aside>
  )
}

function Kpi({ label, value, note, tone = 'ok' }: { label: string; value: string; note: string; tone?: Tone }) {
  return (
    <Panel className="p-4">
      <div className="text-[11px] text-muted">{label}</div>
      <div className="mt-1 text-[22px] font-semibold leading-none tracking-tight">{value}</div>
      <div className="mt-2">
        <Chip tone={tone}>{note}</Chip>
      </div>
    </Panel>
  )
}

const sales14 = [48, 56, 52, 64, 70, 66, 78, 84, 80, 92, 98, 94, 108, 116]
const purchase14 = [36, 30, 44, 34, 52, 38, 40, 58, 36, 48, 62, 40, 50, 44]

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

function TopProducts() {
  const rows = [
    ['Paracetamol 650 mg', '1,240', '₹39,680'],
    ['Pantoprazole 40 mg', '688', '₹50,912'],
    ['Metformin 500 mg', '540', '₹14,310'],
    ['Cetirizine 10 mg', '502', '₹14,307'],
  ]
  return (
    <Panel className="h-full p-4">
      <PanelTitle right={<span className="text-[10.5px] text-muted">By revenue</span>}>Top products</PanelTitle>
      <div className="mt-2">
        {rows.map((row) => (
          <div key={row[0]} className="grid grid-cols-[1fr_64px_80px] items-center border-t border-line py-1.5 text-[12px] first:border-t-0">
            <span className="font-medium">{row[0]}</span>
            <span className="text-right text-muted">{row[1]}</span>
            <span className="text-right font-semibold">{row[2]}</span>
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
              <span className="text-muted">{qty} left</span>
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
          <div key={row[1]} className="grid grid-cols-[1.5fr_70px_76px_44px_74px] items-center gap-2 border-t border-line py-2 text-[12px] first:border-t-0">
            <span className="font-medium">{row[0]}</span>
            <span className="text-muted">{row[1]}</span>
            <span className="text-muted">{row[2]}</span>
            <span className="text-right font-semibold">{row[3]}</span>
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
            <span className="text-[12px] font-semibold">{row[2]}</span>
          </div>
        ))}
      </div>
    </Panel>
  )
}

export function DashboardMock({ variant }: { variant: 'hero' | 'full' }) {
  const full = variant === 'full'
  const width = full ? 1200 : 1120
  const height = full ? 740 : 660
  const sideWidth = full ? 196 : 188

  return (
    <Window className="select-none" label="Mediverese · Dashboard">
      <div className="flex bg-ivory" style={{ width, height: height - 36 }}>
        <Sidebar active="Dashboard" width={sideWidth} />
        <div className="flex min-w-0 flex-1 flex-col gap-3 p-6">
          <div className="flex items-center justify-between">
            <div>
              <div className="text-[17px] font-semibold tracking-tight">Good morning</div>
              <div className="text-[11.5px] text-muted">Overview of your pharmacy today</div>
            </div>
            <div className="flex items-center gap-2">
              <Chip>Sample data</Chip>
              <div className="flex rounded-lg border border-line bg-white p-0.5 text-[11.5px]">
                <span className="rounded-md bg-forest px-3 py-1 font-semibold text-ivory">Today</span>
                <span className="px-3 py-1 text-muted">7 Days</span>
                <span className="px-3 py-1 text-muted">This Month</span>
              </div>
            </div>
          </div>

          <div className={`grid gap-3 ${full ? 'grid-cols-5' : 'grid-cols-4'}`}>
            <Kpi label="Sales" value="₹1,86,420" note="+12.4% vs yesterday" />
            <Kpi label="Gross profit" value="₹31,870" note="+8.1%" />
            {full ? <Kpi label="Purchases" value="₹87,935" note="3 bills today" tone="neutral" /> : null}
            <Kpi label="Bills" value="142" note="Avg ₹1,313" tone="neutral" />
            <Kpi label="Total due" value="₹94,300" note="18 customers" tone="warn" />
          </div>

          <div className="grid min-h-0 flex-none gap-3" style={{ gridTemplateColumns: full ? '1fr 352px' : '1fr 312px', height: full ? 250 : 214 }}>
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
                {full ? 'Sales and purchases · last 14 days' : 'Last 14 days'}
              </PanelTitle>
              <div className="mt-3 min-h-0 flex-1">
                {full ? (
                  <AreaLine values={sales14} secondary={purchase14} width={600} height={full ? 170 : 130} delay={0.2} />
                ) : (
                  <Bars values={[62, 74, 58, 88, 96, 81, 112, 90, 104, 118, 99, 124, 131, 146]} height={140} highlight={13} gap={8} delay={0.5} />
                )}
              </div>
            </Panel>
            <ExpiryList />
          </div>

          <div className="grid flex-1 gap-3" style={{ gridTemplateColumns: full ? '1fr 352px' : '1fr 312px' }}>
            {full ? <InventoryTable /> : <TopProducts />}
            {full ? <RecentPurchases /> : <LowStock />}
          </div>
        </div>
      </div>
    </Window>
  )
}

/* ------------------------------------------------------------------ */
/* Feature mockups (designed at 560 x 440)                             */
/* ------------------------------------------------------------------ */

export function BillingMock() {
  const lines = [
    ['Paracetamol 650 mg', '2', '32.00', '64.00'],
    ['Cetirizine 10 mg', '1', '28.50', '28.50'],
    ['Azithromycin 500 mg', '1', '118.00', '118.00'],
    ['Pantoprazole 40 mg', '2', '74.00', '148.00'],
  ]
  const modes = ['Cash', 'UPI', 'Card', 'Split', 'Due']
  return (
    <Window className="select-none" label="Mediverese · Billing">
      <div className="flex bg-ivory" style={{ width: 560, height: 404 }}>
        <div className="flex min-w-0 flex-1 flex-col gap-3 p-4">
          <div className="flex items-center gap-2 rounded-xl border border-line bg-white px-3 py-2.5 text-[12px] text-muted">
            <ScanLine size={15} className="text-forest" />
            Scan barcode or search medicine
            <span className="ml-auto rounded-md bg-paper px-1.5 py-0.5 text-[10px] font-semibold">F2</span>
          </div>
          <Panel className="flex-1 p-3">
            <div className="grid grid-cols-[1fr_30px_52px_60px] gap-2 pb-2 text-[10.5px] font-semibold text-muted">
              <span>Item</span>
              <span className="text-right">Qty</span>
              <span className="text-right">Rate</span>
              <span className="text-right">Amount</span>
            </div>
            {lines.map((line) => (
              <div key={line[0]} className="grid grid-cols-[1fr_30px_52px_60px] gap-2 border-t border-line py-2.5 text-[12px]">
                <span className="font-medium">{line[0]}</span>
                <span className="text-right text-muted">{line[1]}</span>
                <span className="text-right text-muted">{line[2]}</span>
                <span className="text-right font-semibold">{line[3]}</span>
              </div>
            ))}
            <div className="mt-1 flex items-center gap-1.5 border-t border-dashed border-line pt-2.5 text-[11.5px] text-muted">
              <Plus size={13} /> Add next item
            </div>
          </Panel>
          <div className="flex gap-1.5">
            {modes.map((mode) => (
              <span
                key={mode}
                className={`flex-1 rounded-lg border py-1.5 text-center text-[11.5px] font-medium ${
                  mode === 'UPI' ? 'border-forest bg-forest text-ivory' : 'border-line bg-white text-muted'
                }`}
              >
                {mode}
              </span>
            ))}
          </div>
        </div>
        <div className="flex w-[188px] shrink-0 flex-col border-l border-line bg-white p-4">
          <div className="text-[10.5px] text-muted">Customer</div>
          <div className="text-[12.5px] font-semibold">Walk-in customer</div>
          <div className="mt-4 flex flex-col gap-2 text-[12px]">
            <Row label="Subtotal" value="358.50" />
            <Row label="Discount" value="−18.50" />
            <Row label="GST 5%" value="17.00" />
          </div>
          <div className="mt-3 border-t border-line pt-3">
            <div className="text-[10.5px] text-muted">Total payable</div>
            <div className="text-[28px] font-semibold leading-tight tracking-tight">₹357.00</div>
          </div>
          <div className="mt-auto flex flex-col gap-2">
            <span className="rounded-lg border border-line py-2 text-center text-[12px] font-semibold text-muted">Hold bill</span>
            <span className="rounded-lg bg-forest py-2.5 text-center text-[12px] font-semibold text-ivory">Save and print</span>
          </div>
        </div>
      </div>
    </Window>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between">
      <span className="text-muted">{label}</span>
      <span className="font-medium">{value}</span>
    </div>
  )
}

export function InventoryMock() {
  const rows: Array<[string, string, string, number, string, Tone]> = [
    ['Paracetamol 650 mg', 'PC2503', 'Mar 2027', 84, '840', 'ok'],
    ['Metformin 500 mg', 'MF7716', 'Jan 2027', 18, '96', 'warn'],
    ['Cetirizine 10 mg', 'CZ2417', 'Dec 2026', 44, '220', 'risk'],
    ['Pantoprazole 40 mg', 'PN8820', 'Dec 2026', 62, '312', 'warn'],
    ['Amlodipine 5 mg', 'AM3092', 'Aug 2027', 9, '48', 'risk'],
    ['ORS sachets', 'OR5521', 'Jun 2027', 30, '150', 'ok'],
  ]
  const labels: Record<Tone, string> = { ok: 'Healthy', warn: 'Watch', risk: 'Act now', neutral: '' }
  return (
    <Window className="select-none" label="Mediverese · Inventory">
      <div className="bg-ivory p-4" style={{ width: 560, height: 404 }}>
        <div className="flex items-center gap-2 text-[11.5px]">
          {['All batches', 'Low stock', 'Expiring', 'Dead stock'].map((tab, index) => (
            <span
              key={tab}
              className={`rounded-full px-3 py-1.5 font-medium ${index === 0 ? 'bg-forest text-ivory' : 'bg-white text-muted ring-1 ring-line'}`}
            >
              {tab}
            </span>
          ))}
          <span className="ml-auto flex items-center gap-1.5 rounded-full bg-white px-3 py-1.5 text-muted ring-1 ring-line">
            <Search size={12} /> Search
          </span>
        </div>
        <Panel className="mt-3 p-3">
          <div className="grid grid-cols-[1.5fr_60px_70px_1fr_72px] gap-2 pb-2 text-[10.5px] font-semibold text-muted">
            <span>Medicine</span>
            <span>Batch</span>
            <span>Expiry</span>
            <span>Stock level</span>
            <span className="text-right">Status</span>
          </div>
          {rows.map((row, index) => (
            <div key={row[1]} className="grid grid-cols-[1.5fr_60px_70px_1fr_72px] items-center gap-2 border-t border-line py-2 text-[12px]">
              <span className="font-medium">{row[0]}</span>
              <span className="text-muted">{row[1]}</span>
              <span className="text-muted">{row[2]}</span>
              <span className="flex items-center gap-2">
                <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-paper">
                  <motion.span
                    className={`block h-1.5 rounded-full ${row[5] === 'ok' ? 'bg-forest' : row[5] === 'warn' ? 'bg-[#B98A2E]' : 'bg-[#9B3A2D]'}`}
                    style={{ width: `${row[3]}%`, transformOrigin: 'left' }}
                    initial={{ scaleX: 0 }}
                    whileInView={{ scaleX: 1 }}
                    viewport={{ once: true, amount: 0.4 }}
                    transition={{ duration: 0.8, delay: index * 0.07, ease: [0.22, 1, 0.36, 1] }}
                  />
                </span>
                <span className="w-7 text-right text-[11px] text-muted">{row[4]}</span>
              </span>
              <span className="text-right">
                <Chip tone={row[5]}>{labels[row[5]]}</Chip>
              </span>
            </div>
          ))}
        </Panel>
        <div className="mt-3 flex items-center justify-between rounded-xl bg-forest px-4 py-3 text-ivory">
          <span className="text-[12px]">Oldest expiry is sold first when you bill</span>
          <span className="rounded-full bg-ivory/15 px-2.5 py-1 text-[10.5px] font-semibold">First expiry, first out</span>
        </div>
      </div>
    </Window>
  )
}

export function PurchaseMock() {
  const rows: Array<[string, string, string, string, string, boolean]> = [
    ['Paracetamol 650 mg', 'PC2511', '03/28', '200', '21.40', false],
    ['Pantoprazole 40 mg', 'PN9034', '09/27', '120', '49.80', false],
    ['Metformin 500 mg', 'MF8120', '11/27', '300', '14.15', true],
    ['Cetirizine 10 mg', 'CZ2602', '05/28', '150', '18.90', false],
  ]
  return (
    <Window className="select-none" label="Mediverese · Purchases">
      <div className="flex gap-3 bg-ivory p-4" style={{ width: 560, height: 404 }}>
        <div className="relative w-[148px] shrink-0 overflow-hidden rounded-xl border border-line bg-white p-3 shadow-soft">
          <div className="text-[9px] font-bold tracking-wide text-muted">TAX INVOICE</div>
          <div className="mt-2 space-y-1.5">
            {[90, 70, 84, 60, 78, 66, 88, 54, 72, 80, 58, 76, 64, 70].map((w, i) => (
              <div key={i} className="h-1.5 rounded-full bg-paper" style={{ width: `${w}%` }} />
            ))}
          </div>
          <div className="scan-beam absolute inset-x-0 top-6 h-10 bg-gradient-to-b from-forest/0 via-forest/25 to-forest/0" />
          <div className="absolute inset-x-3 bottom-3 flex items-center gap-1.5 rounded-md bg-forest px-2 py-1.5 text-[10px] font-semibold text-ivory">
            <ScanLine size={12} /> Reading bill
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
            {rows.map((row) => (
              <div
                key={row[1]}
                className={`grid grid-cols-[1fr_52px_42px_40px_44px] items-center gap-1.5 border-t border-line py-2 text-[11px] ${row[5] ? 'rounded-md bg-[#F6DCD7]/60' : ''}`}
              >
                <span className="truncate font-medium">{row[0]}</span>
                <span className="text-muted">{row[1]}</span>
                <span className="text-muted">{row[2]}</span>
                <span className="text-right">{row[3]}</span>
                <span className={`text-right ${row[5] ? 'font-semibold text-[#9B3A2D]' : ''}`}>{row[4]}</span>
              </div>
            ))}
          </Panel>
          <div className="flex items-start gap-2 rounded-xl border border-[#E8C9C2] bg-[#FBEFEC] p-3 text-[11px] leading-snug text-[#7C3126]">
            <TriangleAlert size={14} className="mt-0.5 shrink-0" />
            One rate looks unusual. Check it against the paper bill before saving.
          </div>
          <div className="mt-auto flex gap-2">
            <span className="flex-1 rounded-lg border border-line bg-white py-2.5 text-center text-[12px] font-semibold text-muted">Edit rows</span>
            <span className="flex-1 rounded-lg bg-forest py-2.5 text-center text-[12px] font-semibold text-ivory">Save purchase</span>
          </div>
        </div>
      </div>
    </Window>
  )
}

export function AnalyticsMock() {
  const products: Array<[string, number, string]> = [
    ['Pantoprazole 40 mg', 100, '₹50,912'],
    ['Paracetamol 650 mg', 78, '₹39,680'],
    ['Metformin 500 mg', 36, '₹14,310'],
  ]
  const stats: Array<[string, string, string, Tone]> = [
    ['Net revenue', '₹8,42,300', '+9.6%', 'ok'],
    ['Gross profit', '₹1,38,900', '+7.2%', 'ok'],
    ['Margin', '16.5%', 'vs 16.9%', 'warn'],
  ]
  return (
    <Window className="select-none" label="Mediverese · Reports">
      <div className="bg-ivory p-4" style={{ width: 560, height: 404 }}>
        <div className="grid grid-cols-3 gap-3">
          {stats.map(([label, value, delta, tone]) => (
            <Panel key={label} className="p-3">
              <div className="text-[11px] text-muted">{label}</div>
              <div className="mt-0.5 flex items-baseline justify-between gap-2">
                <span className="text-[20px] font-semibold leading-tight tracking-tight">{value}</span>
                <Chip tone={tone}>{delta}</Chip>
              </div>
            </Panel>
          ))}
        </div>
        <Panel className="mt-3 p-3">
          <PanelTitle right={<Chip>This month</Chip>}>Revenue against previous period</PanelTitle>
          <div className="mt-2" style={{ height: 100 }}>
            <AreaLine values={sales14} secondary={purchase14.map((v) => v + 30)} width={500} height={100} delay={0.1} />
          </div>
        </Panel>
        <Panel className="mt-3 p-3">
          <PanelTitle>Best sellers</PanelTitle>
          <div className="mt-2 flex flex-col gap-2">
            {products.map(([name, pct, amount], index) => (
              <div key={name} className="grid grid-cols-[132px_1fr_62px] items-center gap-3 text-[11.5px]">
                <span className="font-medium">{name}</span>
                <span className="h-1.5 overflow-hidden rounded-full bg-paper">
                  <motion.span
                    className="block h-1.5 rounded-full bg-forest"
                    style={{ width: `${pct}%`, transformOrigin: 'left' }}
                    initial={{ scaleX: 0 }}
                    whileInView={{ scaleX: 1 }}
                    viewport={{ once: true, amount: 0.4 }}
                    transition={{ duration: 0.8, delay: 0.2 + index * 0.08, ease: [0.22, 1, 0.36, 1] }}
                  />
                </span>
                <span className="text-right font-semibold">{amount}</span>
              </div>
            ))}
          </div>
        </Panel>
      </div>
    </Window>
  )
}

export function StoreMock() {
  const items: Array<[string, string, string]> = [
    ['Paracetamol 650 mg', 'Strip of 15', '₹32.00'],
    ['Cetirizine 10 mg', 'Strip of 10', '₹28.50'],
    ['ORS sachets', 'Pack of 5', '₹45.00'],
  ]
  return (
    <Window className="select-none" label="yourpharmacy.com">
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
          <div className="mt-2 text-[11.5px] text-ivory/70">Browse medicines and choose home delivery or store pickup.</div>
          <div className="mt-3 flex gap-2 text-[11px] font-semibold">
            <span className="rounded-full bg-ivory px-3 py-1.5 text-deep">Home delivery</span>
            <span className="rounded-full border border-ivory/30 px-3 py-1.5">Store pickup</span>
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
                <span className="text-[12px] font-semibold">{item[2]}</span>
                <span className="grid h-6 w-6 place-items-center rounded-full bg-forest text-ivory">
                  <Plus size={13} />
                </span>
              </div>
            </div>
          ))}
        </div>
      </div>
    </Window>
  )
}

export function AutomationMock() {
  const rows: Array<[string, string, string, Tone, string]> = [
    ['Rajesh Traders', '₹12,400 due', '31-60 days', 'warn', 'Reminder sent'],
    ['Anita Nursing Home', '₹8,950 due', '0-30 days', 'ok', 'Scheduled'],
    ['Kulkarni Clinic', '₹21,300 due', '61-90 days', 'risk', 'Reminder sent'],
  ]
  return (
    <Window className="select-none" label="Mediverese · Reminders">
      <div className="bg-ivory p-4" style={{ width: 560, height: 404 }}>
        <div className="flex items-center justify-between">
          <div className="flex gap-2 text-[11.5px]">
            <span className="rounded-full bg-forest px-3 py-1.5 font-medium text-ivory">Outstanding</span>
            <span className="rounded-full bg-white px-3 py-1.5 font-medium text-muted ring-1 ring-line">Automation</span>
          </div>
          <span className="flex items-center gap-1.5 text-[11px] font-medium text-forest">
            <i className="pulse-dot h-1.5 w-1.5 rounded-full bg-forest" /> Auto-reminders on
          </span>
        </div>
        <Panel className="mt-3 p-3">
          {rows.map((row) => (
            <div key={row[0]} className="flex items-center gap-3 border-t border-line py-2 first:border-t-0">
              <span className="grid h-8 w-8 place-items-center rounded-full bg-mist text-forest">
                <Mail size={14} />
              </span>
              <div className="min-w-0 flex-1">
                <div className="text-[12px] font-semibold">{row[0]}</div>
                <div className="text-[10.5px] text-muted">{row[1]}</div>
              </div>
              <Chip tone={row[3]}>{row[2]}</Chip>
              <span className="flex w-[88px] items-center justify-end gap-1 text-[10.5px] text-muted">
                <Check size={11} className="text-forest" /> {row[4]}
              </span>
            </div>
          ))}
        </Panel>
        <div className="mt-3 grid grid-cols-2 gap-3">
          <Panel className="p-3">
            <div className="flex items-center gap-1.5 text-[11.5px] font-semibold">
              <Bell size={13} className="text-forest" /> Expiry alert
            </div>
            <div className="mt-1.5 text-[11px] leading-snug text-muted">3 batches expire within 60 days. Review them before they become losses.</div>
          </Panel>
          <Panel className="p-3">
            <div className="flex items-center gap-1.5 text-[11.5px] font-semibold">
              <Mail size={13} className="text-forest" /> Email invoice
            </div>
            <div className="mt-1.5 text-[11px] leading-snug text-muted">Send any bill to the customer as a PDF straight from the invoice screen.</div>
          </Panel>
        </div>
        <div className="mt-3 flex items-center justify-between rounded-xl bg-white px-4 py-3 ring-1 ring-line">
          <span className="text-[11.5px] text-muted">Reminders wait until the credit days you set have passed.</span>
          <span className="rounded-full bg-forest px-3 py-1 text-[10.5px] font-semibold text-ivory">Review</span>
        </div>
      </div>
    </Window>
  )
}

/* ------------------------------------------------------------------ */
/* Connected business pieces                                           */
/* ------------------------------------------------------------------ */

export function PhoneStore() {
  const items: Array<[string, string]> = [
    ['Paracetamol 650 mg', '₹32.00'],
    ['Cetirizine 10 mg', '₹28.50'],
    ['ORS sachets', '₹45.00'],
  ]
  return (
    <div className="relative mx-auto h-[500px] w-[250px] rounded-[38px] border-[7px] border-deep bg-deep shadow-float">
      <div className="absolute left-1/2 top-2 z-10 h-4 w-20 -translate-x-1/2 rounded-full bg-deep" />
      <div className="h-full overflow-hidden rounded-[30px] bg-white">
        <div className="bg-forest px-4 pb-4 pt-9 text-ivory">
          <div className="flex items-center gap-1.5 text-[12px] font-semibold">
            <Store size={14} /> Lotus Medical Store
          </div>
          <div className="display mt-3 text-[26px] leading-[1.05]">Medicines, delivered or ready to collect.</div>
        </div>
        <div className="flex gap-2 px-4 pt-3 text-[10.5px] font-semibold">
          <span className="rounded-full bg-forest px-3 py-1 text-ivory">Delivery</span>
          <span className="rounded-full bg-paper px-3 py-1 text-muted">Pickup</span>
        </div>
        <div className="mt-3 flex flex-col gap-2 px-4">
          {items.map((item) => (
            <div key={item[0]} className="flex items-center gap-3 rounded-xl border border-line p-2.5">
              <span className="grid h-10 w-10 place-items-center rounded-lg bg-mist text-forest">
                <Package size={16} />
              </span>
              <div className="min-w-0 flex-1">
                <div className="truncate text-[11.5px] font-semibold">{item[0]}</div>
                <div className="text-[11px] text-muted">{item[1]}</div>
              </div>
              <span className="grid h-6 w-6 place-items-center rounded-full bg-forest text-ivory">
                <Plus size={12} />
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

export function WhatsAppMock() {
  return (
    <div className="mx-auto w-full max-w-[330px] overflow-hidden rounded-[26px] border border-line bg-white shadow-float">
      <div className="flex items-center gap-3 bg-forest px-4 py-3 text-ivory">
        <span className="grid h-9 w-9 place-items-center rounded-full bg-ivory/15">
          <LogoMark size={22} />
        </span>
        <div>
          <div className="text-[13px] font-semibold">Lotus Medical Store</div>
          <div className="text-[10.5px] text-ivory/70">Stock enquiries</div>
        </div>
      </div>
      <div className="flex flex-col gap-2.5 bg-[#EEF1EA] p-4">
        <div className="max-w-[82%] self-end rounded-2xl rounded-br-md bg-[#DDE8D5] px-3.5 py-2.5 text-[12.5px]">
          pantoprazole 40, cetirizine 10
        </div>
        <div className="max-w-[88%] self-start rounded-2xl rounded-bl-md bg-white px-3.5 py-2.5 text-[12.5px] leading-relaxed shadow-soft">
          <div>
            <span className="font-semibold">Pantoprazole 40 mg</span>
            <br />
            In stock · ₹74.00
          </div>
          <div className="mt-2">
            <span className="font-semibold">Cetirizine 10 mg</span>
            <br />
            Low stock · ₹28.50
          </div>
        </div>
      </div>
    </div>
  )
}
