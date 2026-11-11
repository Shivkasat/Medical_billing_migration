import { ArrowUp } from 'lucide-react'
import { APP_LOGIN_URL, CONTACT_EMAIL } from '../config'
import { useDialog } from '../dialog'
import { Logo } from './primitives'

const linkClass = 'text-[14px] text-ivory/60 transition hover:text-ivory'
const headingClass = 'text-[13px] font-semibold tracking-wide text-ivory'

// Deterministic subtle starlight/particle coordinates for the obsidian footer backdrop (CSP-safe pure SVG)
const stars: Array<[number, number, number, number]> = [
  [48, 26, 1.1, 0.32], [112, 64, 0.8, 0.22], [176, 18, 1.3, 0.36], [238, 92, 0.9, 0.24],
  [294, 42, 1.0, 0.28], [358, 14, 1.5, 0.42], [412, 74, 0.8, 0.2], [468, 34, 1.2, 0.3],
  [526, 88, 0.9, 0.22], [584, 22, 1.4, 0.38], [642, 60, 0.8, 0.18], [704, 16, 1.1, 0.34],
  [764, 78, 1.3, 0.28], [822, 38, 0.9, 0.24], [886, 14, 1.4, 0.4], [944, 66, 0.8, 0.2],
  [1008, 28, 1.2, 0.32], [1068, 84, 1.0, 0.26], [1126, 20, 1.3, 0.35], [1174, 58, 0.8, 0.22],
  [84, 134, 0.9, 0.16], [202, 148, 1.1, 0.18], [336, 128, 0.8, 0.15], [492, 142, 1.2, 0.2],
  [618, 126, 0.9, 0.16], [748, 146, 1.1, 0.18], [898, 132, 0.8, 0.14], [1034, 144, 1.2, 0.18],
  [1152, 124, 0.9, 0.16],
]

function MonumentalWordmark() {
  return (
    <div className="relative mx-auto flex w-full max-w-[1240px] select-none items-center justify-center px-4 py-10 sm:px-8 sm:py-14">
      <svg
        viewBox="0 0 1200 170"
        className="w-full overflow-visible"
        role="img"
        aria-label="Mediverse"
      >
        <defs>
          <linearGradient id="mediverse-wordmark-fill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#F4F6F4" stopOpacity="0.34" />
            <stop offset="48%" stopColor="#C8CFCA" stopOpacity="0.18" />
            <stop offset="100%" stopColor="#8E9691" stopOpacity="0.02" />
          </linearGradient>
          <linearGradient id="mediverse-wordmark-stroke" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.22" />
            <stop offset="70%" stopColor="#FFFFFF" stopOpacity="0.04" />
            <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0" />
          </linearGradient>
        </defs>
        <text
          x="600"
          y="138"
          textAnchor="middle"
          fill="url(#mediverse-wordmark-fill)"
          stroke="url(#mediverse-wordmark-stroke)"
          strokeWidth="1"
          fontFamily='"Hanken Grotesk", system-ui, sans-serif'
          fontWeight="700"
          fontSize="158"
          letterSpacing="12"
        >
          MEDIVERSE
        </text>
      </svg>
    </div>
  )
}

export function Footer() {
  const { open } = useDialog()
  return (
    <footer className="on-dark footer-obsidian relative overflow-hidden text-ivory">
      <svg
        aria-hidden="true"
        viewBox="0 0 1200 220"
        preserveAspectRatio="xMidYMin slice"
        className="pointer-events-none absolute inset-x-0 top-0 h-[260px] w-full"
      >
        {stars.map(([cx, cy, r, opacity], idx) => (
          <circle key={idx} cx={cx} cy={cy} r={r} fill="#F4F6F4" opacity={opacity} />
        ))}
      </svg>

      <div className="relative">
        <MonumentalWordmark />

        <div className="wrap pb-12 sm:pb-14">
          <div className="border-t border-white/15 pt-12 sm:pt-14">
            <div className="grid gap-10 md:grid-cols-12">
              <div className="md:col-span-4">
                <Logo dark />
                <p className="mt-4 max-w-[18rem] text-[14px] leading-relaxed text-ivory/55">
                  Pharmacy billing, batch-wise inventory, AI purchasing and storefront — unified in one calm workspace.
                </p>
                <div className="mt-5 flex flex-wrap items-center gap-2.5">
                  <button
                    type="button"
                    onClick={() => open('demo')}
                    className="rounded-full bg-ivory px-4 py-2 text-[13px] font-semibold text-deep transition hover:bg-white"
                  >
                    Book a Demo
                  </button>
                  <a
                    href={APP_LOGIN_URL}
                    className="rounded-full border border-white/20 px-4 py-2 text-[13px] font-medium text-ivory/80 transition hover:border-white/45 hover:text-ivory"
                  >
                    Workspace login
                  </a>
                </div>
              </div>

              <nav aria-label="Footer" className="grid grid-cols-2 gap-8 sm:grid-cols-4 md:col-span-8">
                <div>
                  <h3 className={headingClass}>Product</h3>
                  <ul className="mt-4 space-y-2.5">
                    <li>
                      <a href="#platform" className={linkClass}>
                        Dashboard
                      </a>
                    </li>
                    <li>
                      <a href="#features" className={linkClass}>
                        Voice &amp; POS Billing
                      </a>
                    </li>
                    <li>
                      <a href="#features" className={linkClass}>
                        Batch Inventory
                      </a>
                    </li>
                    <li>
                      <a href="#features" className={linkClass}>
                        AI Bill Entry
                      </a>
                    </li>
                    <li>
                      <a href="#features" className={linkClass}>
                        GST &amp; Reports
                      </a>
                    </li>
                  </ul>
                </div>

                <div>
                  <h3 className={headingClass}>Channels</h3>
                  <ul className="mt-4 space-y-2.5">
                    <li>
                      <a href="#features" className={linkClass}>
                        Online Storefront
                      </a>
                    </li>
                    <li>
                      <a href="#features" className={linkClass}>
                        WhatsApp Stock Bot
                      </a>
                    </li>
                    <li>
                      <a href="#features" className={linkClass}>
                        Payment Reminders
                      </a>
                    </li>
                    <li>
                      <a href="#pricing" className={linkClass}>
                        Multi-branch
                      </a>
                    </li>
                  </ul>
                </div>

                <div>
                  <h3 className={headingClass}>Company</h3>
                  <ul className="mt-4 space-y-2.5">
                    <li>
                      <a href="#why" className={linkClass}>
                        Why Mediverse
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
                      <a href="#contact" className={linkClass}>
                        Contact
                      </a>
                    </li>
                  </ul>
                </div>

                <div>
                  <h3 className={headingClass}>Legal</h3>
                  <ul className="mt-4 space-y-2.5">
                    <li>
                      <button type="button" onClick={() => open('privacy')} className={linkClass}>
                        Privacy Policy
                      </button>
                    </li>
                    <li>
                      <button type="button" onClick={() => open('terms')} className={linkClass}>
                        Terms of Service
                      </button>
                    </li>
                    <li>
                      <a href={`mailto:${CONTACT_EMAIL}`} className={linkClass}>
                        Email Support
                      </a>
                    </li>
                  </ul>
                </div>
              </nav>
            </div>

            <div className="mt-12 flex flex-wrap items-center justify-between gap-4 border-t border-white/10 pt-6 text-[13px] text-ivory/45">
              <span>© 2026 Mediverse. All rights reserved.</span>
              <a
                href="#home"
                className="inline-flex items-center gap-1.5 rounded-full border border-white/15 px-3.5 py-1.5 text-[12.5px] text-ivory/70 transition hover:border-white/40 hover:text-ivory"
              >
                Back to top <ArrowUp size={13} />
              </a>
            </div>
          </div>
        </div>
      </div>
    </footer>
  )
}
