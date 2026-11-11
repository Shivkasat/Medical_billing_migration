import { Check, Copy } from 'lucide-react'
import { useState } from 'react'
import { CONTACT_EMAIL } from '../config'
import { useDialog } from '../dialog'
import { Btn, Eyebrow, Reveal } from './primitives'

export function FinalCta() {
  const { open } = useDialog()
  const [copied, setCopied] = useState(false)

  const copyEmail = async () => {
    try {
      await navigator.clipboard.writeText(CONTACT_EMAIL)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      setCopied(false)
    }
  }

  return (
    <section id="contact" className="on-dark relative overflow-hidden bg-forest py-28 text-ivory sm:py-40">
      <div
        aria-hidden="true"
        className="bg-grid-dark pointer-events-none absolute inset-0 opacity-60 [mask-image:radial-gradient(65%_65%_at_50%_50%,#000,transparent)]"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-48 left-1/2 h-[520px] w-[980px] -translate-x-1/2 rounded-full bg-deep/70 blur-[120px]"
      />
      <Reveal className="wrap relative text-center">
        <Eyebrow dark className="mx-auto mb-5 justify-center">
          Start with a walkthrough
        </Eyebrow>
        <h2 className="display mx-auto max-w-[14ch] text-[clamp(3.2rem,8.4vw,7.6rem)]">Ready for a better way?</h2>
        <p className="mx-auto mt-7 max-w-[32rem] text-[17px] leading-relaxed text-ivory/75 sm:text-[19px]">
          Discover a calmer, faster way to run billing, inventory and purchasing in your pharmacy.
        </p>
        <div className="mt-10 flex flex-col items-center justify-center gap-4 sm:flex-row">
          <Btn variant="light" onClick={() => open('demo')} className="w-full sm:w-auto">
            Experience Mediverse
          </Btn>
          <div className="inline-flex items-center gap-2 rounded-full border border-ivory/25 px-4 py-2.5 text-[14px]">
            <a href={`mailto:${CONTACT_EMAIL}`} className="font-medium text-ivory/90 transition hover:text-ivory">
              {CONTACT_EMAIL}
            </a>
            <button
              type="button"
              onClick={copyEmail}
              aria-label="Copy email address"
              className="grid h-7 w-7 place-items-center rounded-full bg-ivory/10 text-ivory transition hover:bg-ivory/20"
            >
              {copied ? <Check size={13} /> : <Copy size={13} />}
            </button>
          </div>
        </div>
      </Reveal>
    </section>
  )
}
