import { ArrowUp } from 'lucide-react'
import { APP_LOGIN_URL, CONTACT_EMAIL } from '../config'
import { useDialog } from '../dialog'
import { Logo } from './primitives'

const linkClass = 'text-[14.5px] text-ivory/65 transition hover:text-ivory'

export function Footer() {
  const { open } = useDialog()
  return (
    <footer className="on-dark bg-deep text-ivory">
      <div className="wrap py-14 sm:py-16">
        <div className="flex flex-col gap-10 md:flex-row md:items-start md:justify-between">
          <div className="max-w-[20rem]">
            <Logo dark />
            <p className="mt-4 text-[14.5px] leading-relaxed text-ivory/60">
              Pharmacy software, beautifully connected. Built for counters, stockrooms and multi-branch teams.
            </p>
            <a
              href={`mailto:${CONTACT_EMAIL}`}
              className="mt-4 inline-block text-[13.5px] font-medium text-sage underline decoration-sage/40 underline-offset-4 hover:text-ivory"
            >
              {CONTACT_EMAIL}
            </a>
          </div>
          <nav aria-label="Footer">
            <ul className="grid grid-cols-2 gap-x-14 gap-y-3 sm:grid-cols-3">
              <li>
                <a href="#platform" className={linkClass}>
                  Platform
                </a>
              </li>
              <li>
                <a href="#features" className={linkClass}>
                  Features
                </a>
              </li>
              <li>
                <a href="#why" className={linkClass}>
                  Why Medverse
                </a>
              </li>
              <li>
                <a href="#pricing" className={linkClass}>
                  Pricing
                </a>
              </li>
              <li>
                <a href="#faq" className={linkClass}>
                  FAQ
                </a>
              </li>
              <li>
                <a href={APP_LOGIN_URL} className={linkClass}>
                  Workspace login
                </a>
              </li>
              <li>
                <button type="button" onClick={() => open('demo')} className={linkClass}>
                  Get a Demo
                </button>
              </li>
              <li>
                <button type="button" onClick={() => open('privacy')} className={linkClass}>
                  Privacy
                </button>
              </li>
              <li>
                <button type="button" onClick={() => open('terms')} className={linkClass}>
                  Terms
                </button>
              </li>
            </ul>
          </nav>
        </div>
        <div className="mt-12 flex flex-wrap items-center justify-between gap-4 border-t border-ivory/10 pt-6 text-[13px] text-ivory/45">
          <span>© 2026 Medverse. All rights reserved.</span>
          <a
            href="#home"
            className="inline-flex items-center gap-1.5 rounded-full border border-ivory/15 px-3.5 py-1.5 text-[12.5px] text-ivory/70 transition hover:border-ivory/40 hover:text-ivory"
          >
            Back to top <ArrowUp size={13} />
          </a>
        </div>
      </div>
    </footer>
  )
}
