import { AnimatePresence, motion } from 'framer-motion'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { Eyebrow, Reveal } from './primitives'

type Category = 'All' | 'Billing & Voice' | 'Inventory & AI' | 'Setup & Plans'

const items: Array<{ q: string; a: string; category: Exclude<Category, 'All'> }> = [
  {
    category: 'Billing & Voice',
    q: 'What is Mediverse?',
    a: 'Mediverse is a platform for pharmacies that brings billing, batch-wise inventory, purchasing, reporting and customer follow-ups into one connected workspace.',
  },
  {
    category: 'Billing & Voice',
    q: 'How does Voice Billing work, and is my audio kept private?',
    a: 'Voice Billing runs on a local speech model inside your deployment — no customer audio is sent to third-party speech APIs. Staff can speak items in English, Hindi/Hinglish or Marathi, review matched medicines and branch stock in a confirmation table, and add them to the bill.',
  },
  {
    category: 'Billing & Voice',
    q: 'Does it handle GST?',
    a: 'Yes. GST is applied on every bill, and a GST report summarises the tax you collected and the input tax on your purchases.',
  },
  {
    category: 'Inventory & AI',
    q: 'What can Mediverse do for purchasing and stock?',
    a: 'It tracks batch-wise stock with FEFO (first expiry, first out) at billing, highlights low-stock and near-expiry items, and uses AI bill reading to convert supplier invoices into verified purchase entries.',
  },
  {
    category: 'Setup & Plans',
    q: 'Who is Mediverse built for?',
    a: 'Retail pharmacies and medical stores. Owners, managers and counter staff each get the tools and permissions that fit their role.',
  },
  {
    category: 'Setup & Plans',
    q: 'Can my whole team use it?',
    a: 'Yes. Owners can create staff accounts with granular roles and permissions, and sensitive actions are recorded in an audit trail.',
  },
  {
    category: 'Setup & Plans',
    q: 'Which platforms are supported?',
    a: 'Mediverse runs in a modern web browser today. A dedicated Windows installer, including shared-network setups for stores with several counters, is planned and will be announced when it is ready.',
  },
  {
    category: 'Inventory & AI',
    q: 'Does it work without an internet connection?',
    a: 'Mediverse is delivered as a web application today, while local/offline-ready desktop capabilities are on our roadmap. Tell us about your connectivity during a demo and we will be straightforward about what fits.',
  },
  {
    category: 'Setup & Plans',
    q: 'How does setup and getting a demo work?',
    a: 'Choose Get a Demo anywhere on this page, share a few details about your pharmacy, and we will arrange a walkthrough tailored to your workflow, team roles and inventory.',
  },
]

const categories: Category[] = ['All', 'Billing & Voice', 'Inventory & AI', 'Setup & Plans']

export function Faq() {
  const [category, setCategory] = useState<Category>('All')
  const [openQuestion, setOpenQuestion] = useState<string | null>(items[0].q)

  const filtered = category === 'All' ? items : items.filter((item) => item.category === category)

  return (
    <section id="faq" className="bg-paper py-24 sm:py-32">
      <div className="wrap grid gap-12 lg:grid-cols-12 lg:gap-16">
        <Reveal className="lg:col-span-4">
          <Eyebrow>FAQ</Eyebrow>
          <h2 className="display mt-4 text-[clamp(2.8rem,5vw,4.4rem)]">Questions, answered.</h2>
          <p className="mt-5 max-w-[22rem] text-[16.5px] leading-relaxed text-muted">
            Anything else you would like to know? A demo is the quickest way to see Mediverse with your own workflow in
            mind.
          </p>
          <div className="mt-7 flex flex-wrap gap-2">
            {categories.map((cat) => (
              <button
                key={cat}
                type="button"
                onClick={() => {
                  setCategory(cat)
                  const first = cat === 'All' ? items[0] : items.find((i) => i.category === cat)
                  setOpenQuestion(first?.q ?? null)
                }}
                className={`rounded-full px-3.5 py-1.5 text-[12.5px] font-semibold transition ${
                  category === cat
                    ? 'bg-forest text-ivory'
                    : 'border border-line bg-white text-muted hover:border-forest/40 hover:text-ink'
                }`}
              >
                {cat}
              </button>
            ))}
          </div>
        </Reveal>

        <div className="lg:col-span-8">
          <div className="border-t border-ink/15">
            {filtered.map((item, index) => {
              const open = openQuestion === item.q
              return (
                <div key={item.q} className="border-b border-ink/15">
                  <h3>
                    <button
                      type="button"
                      aria-expanded={open}
                      aria-controls={`faq-panel-${index}`}
                      id={`faq-button-${index}`}
                      onClick={() => setOpenQuestion(open ? null : item.q)}
                      className="flex w-full items-center justify-between gap-6 py-6 text-left text-[18px] font-medium tracking-tight transition-colors hover:text-forest sm:text-[20px]"
                    >
                      <span>{item.q}</span>
                      <span
                        className={`grid h-8 w-8 shrink-0 place-items-center rounded-full border border-ink/15 transition duration-300 ${
                          open ? 'rotate-45 border-forest bg-forest text-ivory' : ''
                        }`}
                      >
                        <Plus size={16} />
                      </span>
                    </button>
                  </h3>
                  <AnimatePresence initial={false}>
                    {open ? (
                      <motion.div
                        id={`faq-panel-${index}`}
                        role="region"
                        aria-labelledby={`faq-button-${index}`}
                        key="content"
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: 'auto', opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
                        className="overflow-hidden"
                      >
                        <p className="max-w-[40rem] pb-7 text-[16.5px] leading-relaxed text-muted">{item.a}</p>
                      </motion.div>
                    ) : null}
                  </AnimatePresence>
                </div>
              )
            })}
          </div>
        </div>
      </div>
    </section>
  )
}
