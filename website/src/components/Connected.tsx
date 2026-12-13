import type { ReactNode } from 'react'
import { WINDOWS_DOWNLOAD_URL } from '../config'
import { BillingMock, PhoneStore, WhatsAppMock } from './mockups'
import { ScaledStage } from './primitives'

function Status({ available, children }: { available: boolean; children: ReactNode }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[12px] font-semibold ${
        available ? 'bg-forest/10 text-forest' : 'border border-dashed border-ink/25 text-muted'
      }`}
    >
      <i className={`h-1.5 w-1.5 rounded-full ${available ? 'bg-forest' : 'bg-ink/30'}`} />
      {children}
    </span>
  )
}

function Tile({
  className = '',
  title,
  text,
  status,
  children,
}: {
  className?: string
  title: string
  text: string
  status: ReactNode
  children: ReactNode
}) {
  return (
    <div className={`flex flex-col overflow-hidden rounded-[32px] bg-paper p-6 sm:p-9 ${className}`}>
      <div className="flex flex-wrap items-center gap-2">{status}</div>
      <h3 className="display mt-5 text-[clamp(2rem,3.2vw,2.8rem)]">{title}</h3>
      <p className="mt-3 max-w-[28rem] text-[15.5px] leading-relaxed text-muted">{text}</p>
      <div className="mt-8 flex flex-1 items-end">{children}</div>
    </div>
  )
}

export function Connected() {
  return (
    <section className="py-24 sm:py-32">
      <div className="wrap">
        <div className="max-w-[46rem]">
          <h2 className="display text-[clamp(2.8rem,6vw,5.2rem)]">Your business. Connected.</h2>
          <p className="mt-6 max-w-[34rem] text-[17px] leading-relaxed text-muted sm:text-[19px]">
            From the billing counter to the customer’s phone, every channel draws on the same stock and the same prices.
          </p>
        </div>

        <div className="mt-14 grid gap-5 sm:mt-20 lg:grid-cols-12">
          <Tile
            className="lg:col-span-7"
            title="Desktop billing"
            text={WINDOWS_DOWNLOAD_URL
              ? 'Run Mediverese on your Windows counter computer or use the web app in your browser.'
              : 'The complete Mediverese workspace on your counter computer, in the browser today. A dedicated Windows installer is planned.'}
            status={
              <>
                <Status available>Available</Status>
                <Status available={Boolean(WINDOWS_DOWNLOAD_URL)}>
                  {WINDOWS_DOWNLOAD_URL ? 'Windows installer available' : 'Windows installer upcoming'}
                </Status>
              </>
            }
          >
            <div className="w-full">
              <ScaledStage width={560} height={440} minScale={0.55} maxScale={1.1}>
                <BillingMock />
              </ScaledStage>
            </div>
          </Tile>

          <Tile
            className="lg:col-span-5"
            title="Online pharmacy website"
            text="A storefront that carries your pharmacy’s name and works beautifully on every phone."
            status={<Status available>Available</Status>}
          >
            <div className="w-full pt-2">
              <PhoneStore />
            </div>
          </Tile>

          <Tile
            className="lg:col-span-5"
            title="WhatsApp"
            text="Customers message your store number and get an instant reply on stock and price."
            status={
              <>
                <Status available>Stock enquiries available</Status>
                <Status available={false}>Ordering upcoming</Status>
              </>
            }
          >
            <div className="w-full">
              <WhatsAppMock />
            </div>
          </Tile>

          <Tile
            className="lg:col-span-7"
            title="On every device you use"
            text="We are extending Mediverese beyond the counter. These capabilities are in planning and are not yet released."
            status={<Status available={false}>Upcoming</Status>}
          >
            <ul className="grid w-full gap-3 sm:grid-cols-2">
              {[
                ['Mobile access', 'An owner’s view of sales, stock and dues on your phone.'],
                ['Shared-network setups', 'Several counters in one store working from the same data.'],
                ['Offline-ready desktop', 'Keep billing even when the internet is down.'],
                ['Multi-location sync', 'Connect separate stores while each keeps working on its own.'],
              ].map(([title, text]) => (
                <li key={title} className="rounded-2xl border border-dashed border-ink/20 p-5">
                  <div className="text-[15.5px] font-semibold">{title}</div>
                  <div className="mt-1.5 text-[14px] leading-relaxed text-muted">{text}</div>
                </li>
              ))}
            </ul>
          </Tile>
        </div>
      </div>
    </section>
  )
}
