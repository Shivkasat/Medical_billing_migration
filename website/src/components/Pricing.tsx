import { Check, ShieldCheck, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { useDialog } from '../dialog'
import { Eyebrow, Reveal } from './primitives'

const plans = [
  {
    name: 'Essential',
    fit: 'For a single pharmacy getting started with connected billing and stock.',
    bestFor: 'single' as const,
    notes: [
      'One store, one counter team',
      'GST billing with cash, UPI, card & due modes',
      'Batch-wise FEFO inventory & expiry alerts',
      'Customer & supplier ledgers',
    ],
    featured: false,
  },
  {
    name: 'Professional',
    fit: 'For growing pharmacies that want AI speed, voice billing and automation.',
    bestFor: 'single' as const,
    badge: 'Most popular',
    notes: [
      'Everything in Essential, plus staff roles & audit trail',
      'AI purchase bill reading & outlier review',
      'Offline multilingual voice billing (EN / HI / MR)',
      'Branded online storefront & WhatsApp stock enquiries',
      'Automated payment reminders & PDF email invoices',
    ],
    featured: true,
  },
  {
    name: 'Enterprise',
    fit: 'For multi-branch pharmacies with bespoke workflows and rollout needs.',
    bestFor: 'multi' as const,
    notes: [
      'Multiple branches managed under one account',
      'Branch-level stock, pricing & role permissions',
      'Consolidated revenue, margin & GST visibility',
      'Guided onboarding & migration with our team',
    ],
    featured: false,
  },
]

const included = [
  'Guided onboarding & setup',
  'GST-compliant tax invoicing',
  'Role-based access & audit log',
  'Direct founder & engineering support',
]

export function Pricing() {
  const { open } = useDialog()
  const [scale, setScale] = useState<'single' | 'multi'>('single')

  return (
    <section id="pricing" className="py-24 sm:py-32">
      <div className="wrap">
        <Reveal className="flex flex-col justify-between gap-8 lg:flex-row lg:items-end">
          <div className="max-w-[46rem]">
            <Eyebrow>Tailored plans</Eyebrow>
            <h2 className="display mt-4 text-[clamp(2.8rem,6vw,5.2rem)]">Plans that grow with your pharmacy.</h2>
            <p className="mt-6 max-w-[34rem] text-[17px] leading-relaxed text-muted sm:text-[19px]">
              Pricing is shaped around your setup. Tell us about your store and we will recommend the right fit.
            </p>
          </div>

          <div
            role="group"
            aria-label="Pharmacy scale"
            className="inline-flex w-fit rounded-full border border-line bg-paper p-1 text-[13.5px] font-medium"
          >
            <button
              type="button"
              onClick={() => setScale('single')}
              className={`rounded-full px-4 py-2 transition ${
                scale === 'single' ? 'bg-forest text-ivory shadow-soft' : 'text-muted hover:text-ink'
              }`}
            >
              Single pharmacy
            </button>
            <button
              type="button"
              onClick={() => setScale('multi')}
              className={`rounded-full px-4 py-2 transition ${
                scale === 'multi' ? 'bg-forest text-ivory shadow-soft' : 'text-muted hover:text-ink'
              }`}
            >
              Multi-branch
            </button>
          </div>
        </Reveal>

        <div className="mt-14 grid gap-5 sm:mt-16 lg:grid-cols-3">
          {plans.map((plan) => {
            const highlighted = scale === 'multi' ? plan.bestFor === 'multi' : plan.featured
            return (
              <div
                key={plan.name}
                className={`flex flex-col rounded-[32px] p-8 transition duration-300 sm:p-10 ${
                  highlighted
                    ? 'on-dark bg-forest text-ivory shadow-float'
                    : 'border border-line bg-white hover:border-forest/30'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <h3 className="display text-[2.6rem]">{plan.name}</h3>
                  {plan.badge && scale === 'single' ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-ivory/15 px-3 py-1 text-[11.5px] font-semibold text-sage">
                      <Sparkles size={12} /> {plan.badge}
                    </span>
                  ) : null}
                  {scale === 'multi' && plan.bestFor === 'multi' ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-ivory/15 px-3 py-1 text-[11.5px] font-semibold text-sage">
                      Recommended
                    </span>
                  ) : null}
                </div>
                <p className={`mt-3 text-[15.5px] leading-relaxed ${highlighted ? 'text-ivory/75' : 'text-muted'}`}>
                  {plan.fit}
                </p>
                <ul
                  className={`mt-8 flex-1 space-y-3 border-t pt-6 ${
                    highlighted ? 'border-ivory/20' : 'border-line'
                  }`}
                >
                  {plan.notes.map((note) => (
                    <li key={note} className="flex items-start gap-3 text-[15px]">
                      <Check
                        size={17}
                        strokeWidth={2.4}
                        className={`mt-[3px] shrink-0 ${highlighted ? 'text-sage' : 'text-forest'}`}
                      />
                      <span>{note}</span>
                    </li>
                  ))}
                </ul>
                <button
                  type="button"
                  onClick={() => open('demo')}
                  className={`mt-10 rounded-full px-6 py-3.5 text-[15px] font-semibold transition duration-300 ${
                    highlighted
                      ? 'bg-ivory text-deep hover:bg-white'
                      : 'border border-ink/15 text-ink hover:border-forest hover:text-forest'
                  }`}
                >
                  Contact for Pricing
                </button>
              </div>
            )
          })}
        </div>

        <div className="mt-10 flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-line bg-paper/70 px-6 py-4">
          <div className="flex items-center gap-2 text-[13.5px] font-semibold text-ink">
            <ShieldCheck size={17} className="text-forest" />
            Included with every Mediverse plan
          </div>
          <ul className="flex flex-wrap gap-x-6 gap-y-2 text-[13.5px] text-muted">
            {included.map((item) => (
              <li key={item} className="flex items-center gap-1.5">
                <span className="h-1 w-1 rounded-full bg-forest" />
                {item}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  )
}
