import { useState } from 'react'
import { RealScreenWindow } from './RealScreens'
import type { ScreenKey } from './RealScreens'
import { Eyebrow, Parallax, Reveal } from './primitives'

const pillars: Array<{ screen: ScreenKey; title: string; text: string }> = [
  { screen: 'Dashboard', title: 'Live overview', text: 'Today’s sales, gross margin and dues in one calm glance.' },
  { screen: 'VoiceBilling', title: 'Counter & voice', text: 'Fast barcode or offline spoken billing with automatic GST.' },
  { screen: 'Inventory', title: 'Batch & expiry', text: 'FEFO batch stock with alerts before medicines expire.' },
  { screen: 'Purchases', title: 'AI bill entry', text: 'Upload distributor invoices and review only outliers.' },
  { screen: 'Reports', title: 'Profit & GST', text: 'Period comparisons, tax summaries and customer ageing.' },
]

export function Showcase() {
  const [activeScreen, setActiveScreen] = useState<ScreenKey>('Dashboard')

  return (
    <section id="platform" className="on-dark relative overflow-hidden bg-deep py-24 text-ivory sm:py-32">
      <div
        aria-hidden="true"
        className="bg-grid-dark pointer-events-none absolute inset-0 [mask-image:radial-gradient(70%_60%_at_50%_30%,#000,transparent)]"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-40 left-1/2 h-[620px] w-[1100px] -translate-x-1/2 rounded-full bg-forest/55 blur-[140px]"
      />
      <div className="wrap relative">
        <Reveal>
          <Eyebrow dark>Connected pharmacy OS</Eyebrow>
          <h2 className="display mt-4 max-w-[16ch] text-[clamp(2.9rem,6.6vw,6rem)] sm:max-w-[20ch]">
            Everything your pharmacy needs. One intelligent platform.
          </h2>
          <div className="mt-6 flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
            <p className="max-w-[36rem] text-[17px] leading-relaxed text-ivory/70 sm:text-[19px]">
              One workspace for the counter, the stockroom and the back office, sharing the same data from the first sale
              to the last reconciliation.
            </p>
            <span className="inline-flex w-fit items-center gap-2 rounded-full border border-ivory/15 bg-ivory/[0.06] px-3.5 py-1.5 text-[12px] font-medium text-sage">
              <span className="h-1.5 w-1.5 rounded-full bg-sage" />
              Click any module below to inspect the real screen
            </span>
          </div>
        </Reveal>

        <div className="mt-12 sm:mt-16">
          <Parallax distance={18}>
            <div className="rounded-[28px] bg-ivory/[0.06] p-2.5 ring-1 ring-ivory/15 shadow-float sm:p-4">
              <RealScreenWindow
                screen={activeScreen}
                darkFrame
                topControls={
                  <div className="hidden rounded-full border border-line bg-white p-0.5 text-[11px] font-medium md:flex">
                    {pillars.map((pillar) => (
                      <button
                        key={pillar.screen}
                        type="button"
                        onClick={() => setActiveScreen(pillar.screen)}
                        className={`rounded-full px-2.5 py-1 transition ${
                          activeScreen === pillar.screen
                            ? 'bg-forest font-semibold text-ivory'
                            : 'text-muted hover:text-ink'
                        }`}
                      >
                        {pillar.title}
                      </button>
                    ))}
                  </div>
                }
              />
            </div>
          </Parallax>
        </div>

        <ul className="mt-14 grid gap-4 border-t border-ivory/15 pt-10 sm:grid-cols-2 lg:grid-cols-5">
          {pillars.map((pillar, index) => {
            const on = activeScreen === pillar.screen
            return (
              <li key={pillar.title}>
                <button
                  type="button"
                  onClick={() => setActiveScreen(pillar.screen)}
                  className={`w-full rounded-2xl border p-4 text-left transition ${
                    on
                      ? 'border-sage/50 bg-ivory/[0.09] text-ivory'
                      : 'border-transparent text-ivory/75 hover:border-ivory/15 hover:bg-ivory/[0.04]'
                  }`}
                >
                  <div className="text-[11px] font-semibold tracking-[0.18em] text-sage">0{index + 1}</div>
                  <h3 className="mt-1.5 text-[16px] font-semibold text-ivory">{pillar.title}</h3>
                  <p className="mt-1.5 text-[14px] leading-relaxed text-ivory/60">{pillar.text}</p>
                </button>
              </li>
            )
          })}
        </ul>
      </div>
    </section>
  )
}
