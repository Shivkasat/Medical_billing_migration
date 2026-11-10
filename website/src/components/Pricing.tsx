import { Check } from 'lucide-react'
import { useDialog } from '../dialog'

const plans = [
  {
    name: 'Essential',
    fit: 'For a single pharmacy getting started with connected billing and stock.',
    notes: ['One store, one team', 'Core billing, inventory and purchasing'],
    featured: false,
  },
  {
    name: 'Professional',
    fit: 'For growing pharmacies that want deeper insight and more automation.',
    notes: ['Teams with roles and permissions', 'Analytics, reminders and an online store'],
    featured: true,
  },
  {
    name: 'Enterprise',
    fit: 'For multi-branch businesses with bespoke requirements.',
    notes: ['Several branches under one account', 'Guided rollout planned with our team'],
    featured: false,
  },
]

export function Pricing() {
  const { open } = useDialog()
  return (
    <section id="pricing" className="py-24 sm:py-32">
      <div className="wrap">
        <div className="max-w-[46rem]">
          <h2 className="display text-[clamp(2.8rem,6vw,5.2rem)]">Plans that grow with your pharmacy.</h2>
          <p className="mt-6 max-w-[34rem] text-[17px] leading-relaxed text-muted sm:text-[19px]">
            Pricing is shaped around your setup. Tell us about your pharmacy and we will recommend the right plan.
          </p>
        </div>

        <div className="mt-14 grid gap-5 sm:mt-20 lg:grid-cols-3">
          {plans.map((plan) => (
            <div
              key={plan.name}
              className={`flex flex-col rounded-[32px] p-8 sm:p-10 ${
                plan.featured ? 'on-dark bg-forest text-ivory shadow-float' : 'border border-line bg-white'
              }`}
            >
              <h3 className="display text-[2.6rem]">{plan.name}</h3>
              <p className={`mt-3 text-[15.5px] leading-relaxed ${plan.featured ? 'text-ivory/70' : 'text-muted'}`}>{plan.fit}</p>
              <ul className={`mt-8 flex-1 space-y-3 border-t pt-6 ${plan.featured ? 'border-ivory/20' : 'border-line'}`}>
                {plan.notes.map((note) => (
                  <li key={note} className="flex items-start gap-3 text-[15px]">
                    <Check size={17} strokeWidth={2.4} className={`mt-[3px] shrink-0 ${plan.featured ? 'text-sage' : 'text-forest'}`} />
                    {note}
                  </li>
                ))}
              </ul>
              <button
                type="button"
                onClick={() => open('demo')}
                className={`mt-10 rounded-full px-6 py-3.5 text-[15px] font-semibold transition duration-300 ${
                  plan.featured
                    ? 'bg-ivory text-deep hover:bg-white'
                    : 'border border-ink/15 text-ink hover:border-forest hover:text-forest'
                }`}
              >
                Contact for Pricing
              </button>
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}
