import { useDialog } from '../dialog'
import { CONTACT_EMAIL } from '../config'
import { Btn } from './primitives'

export function FinalCta() {
  const { open } = useDialog()
  return (
    <section id="contact" className="on-dark relative overflow-hidden bg-forest py-28 text-ivory sm:py-40">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-48 left-1/2 h-[520px] w-[980px] -translate-x-1/2 rounded-full bg-deep/70 blur-[120px]"
      />
      <div className="wrap relative text-center">
        <h2 className="display mx-auto max-w-[14ch] text-[clamp(3.2rem,8.4vw,7.6rem)]">Ready for a better way?</h2>
        <p className="mx-auto mt-7 max-w-[30rem] text-[17px] leading-relaxed text-ivory/70 sm:text-[19px]">
          Discover a smarter way to manage your pharmacy business.
        </p>
        <div className="mt-10 flex flex-col items-center justify-center gap-4 sm:flex-row">
          <Btn variant="light" onClick={() => open('demo')} className="w-full sm:w-auto">
            Experience Mediverese
          </Btn>
          <a
            href={`mailto:${CONTACT_EMAIL}`}
            className="text-[15px] font-medium text-ivory/80 underline decoration-ivory/30 underline-offset-[6px] transition hover:text-ivory hover:decoration-ivory"
          >
            {CONTACT_EMAIL}
          </a>
        </div>
      </div>
      <div className="closing-wordmark" aria-hidden="true">
        <span>Mediverese</span>
      </div>
    </section>
  )
}
