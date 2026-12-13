import { AnimatePresence, motion } from 'framer-motion'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { WINDOWS_DOWNLOAD_URL } from '../config'

const items = [
  {
    q: 'What is Mediverese?',
    a: 'Mediverese is a platform for pharmacies that brings billing, batch-wise inventory, purchasing, reporting and customer follow-ups into one connected workspace.',
  },
  {
    q: 'Who is Mediverese built for?',
    a: 'Retail pharmacies and medical stores. Owners, managers and counter staff each get the tools and permissions that fit their role.',
  },
  {
    q: 'What can Mediverese do today?',
    a: 'Counter billing with GST, batch and expiry tracking, purchase entry with AI bill reading, supplier and customer ledgers, sales and profit reports, payment reminders, an online pharmacy storefront and WhatsApp stock enquiries.',
  },
  {
    q: 'Does it handle GST?',
    a: 'Yes. GST is applied on every bill, and a GST report summarises the tax you collected and the tax on your purchases.',
  },
  {
    q: 'Can my whole team use it?',
    a: 'Yes. Owners can create staff accounts with roles and permissions, and sensitive actions are recorded in an audit trail.',
  },
  {
    q: 'Which platforms are supported?',
    a: WINDOWS_DOWNLOAD_URL
      ? 'Mediverese runs in a modern web browser and is available as a Windows desktop app. Select Download for Windows at the top of this page to get the installer.'
      : 'Mediverese runs in a modern web browser today. A dedicated Windows installer, including shared-network setups for stores with several counters, is planned and will be announced when it is ready.',
  },
  {
    q: 'Does it work without an internet connection?',
    a: WINDOWS_DOWNLOAD_URL
      ? 'The Windows desktop app can run billing offline within its licence allowance. Internet access is needed for activation and periodic licence checks.'
      : 'Mediverese is delivered as a web application today, so it needs a connection. An offline-ready desktop edition is part of our roadmap. Tell us about your connectivity during a demo and we will be straightforward about what fits.',
  },
  {
    q: 'How does setup work?',
    a: 'Start with a demo. We look at how your pharmacy works today and agree the setup that fits, including your users and roles.',
  },
  {
    q: 'How can I get a demo?',
    a: 'Choose Get a Demo anywhere on this page, share a few details about your pharmacy and we will arrange a walkthrough.',
  },
]

export function Faq() {
  const [openIndex, setOpenIndex] = useState<number | null>(0)

  return (
    <section id="faq" className="bg-paper py-24 sm:py-32">
      <div className="wrap grid gap-12 lg:grid-cols-12 lg:gap-16">
        <div className="lg:col-span-4">
          <h2 className="display text-[clamp(2.8rem,5vw,4.4rem)]">Questions, answered.</h2>
          <p className="mt-5 max-w-[22rem] text-[16.5px] leading-relaxed text-muted">
            Anything else you would like to know? A demo is the quickest way to see Mediverese with your own workflow in mind.
          </p>
        </div>
        <div className="lg:col-span-8">
          <div className="border-t border-ink/15">
            {items.map((item, index) => {
              const open = openIndex === index
              return (
                <div key={item.q} className="border-b border-ink/15">
                  <h3>
                    <button
                      type="button"
                      aria-expanded={open}
                      aria-controls={`faq-panel-${index}`}
                      id={`faq-button-${index}`}
                      onClick={() => setOpenIndex(open ? null : index)}
                      className="flex w-full items-center justify-between gap-6 py-6 text-left text-[18px] font-medium tracking-tight transition-colors hover:text-forest sm:text-[20px]"
                    >
                      {item.q}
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
