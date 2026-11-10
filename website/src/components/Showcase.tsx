import { DashboardMock } from './mockups'
import { Parallax, ScaledStage } from './primitives'

const pillars = [
  { title: 'Sales', text: 'Every bill, return and payment in one live view.' },
  { title: 'Inventory', text: 'Batch-wise stock with levels you can trust.' },
  { title: 'Purchase', text: 'Supplier bills, payments and returns, tracked.' },
  { title: 'Analytics', text: 'Revenue, margin and dues, compared by period.' },
  { title: 'Expiry alerts', text: 'See what expires soon, while you can still act.' },
]

export function Showcase() {
  return (
    <section id="platform" className="on-dark relative overflow-hidden bg-deep py-24 text-ivory sm:py-32">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-40 left-1/2 h-[620px] w-[1100px] -translate-x-1/2 rounded-full bg-forest/50 blur-[140px]"
      />
      <div className="wrap relative">
        <h2 className="display max-w-[16ch] text-[clamp(2.9rem,6.6vw,6rem)] sm:max-w-[20ch]">
          Everything your pharmacy needs. One intelligent platform.
        </h2>
        <p className="mt-6 max-w-[36rem] text-[17px] leading-relaxed text-ivory/65 sm:text-[19px]">
          One workspace for the counter, the stockroom and the back office, sharing the same data from the first sale to the
          last reconciliation.
        </p>

        <div className="mt-14 sm:mt-20">
          <Parallax distance={22}>
            <div className="rounded-[28px] bg-ivory/[0.06] p-2.5 ring-1 ring-ivory/10 sm:p-4">
              <ScaledStage width={1200} height={740} minScale={0.5} maxScale={1.25}>
                <DashboardMock variant="full" />
              </ScaledStage>
            </div>
          </Parallax>
        </div>

        <ul className="mt-14 grid gap-x-8 gap-y-8 border-t border-ivory/15 pt-10 sm:grid-cols-2 lg:grid-cols-5">
          {pillars.map((pillar) => (
            <li key={pillar.title}>
              <h3 className="text-[16px] font-semibold">{pillar.title}</h3>
              <p className="mt-2 text-[14.5px] leading-relaxed text-ivory/60">{pillar.text}</p>
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}
