import { useDialog } from '../dialog'
import { Logo } from './primitives'

const linkClass = 'text-[14.5px] text-ivory/65 transition hover:text-ivory'

export function Footer() {
  const { open } = useDialog()
  return (
    <footer className="on-dark bg-deep text-ivory">
      <div className="wrap py-14 sm:py-16">
        <div className="flex flex-col gap-10 md:flex-row md:items-start md:justify-between">
          <div className="max-w-[18rem]">
            <Logo dark />
            <p className="mt-4 text-[14.5px] leading-relaxed text-ivory/55">Pharmacy software, beautifully connected.</p>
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
                <a href="#contact" className={linkClass}>
                  Contact
                </a>
              </li>
              <li>
                <a href="#why" className={linkClass}>
                  About
                </a>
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
        <div className="mt-12 border-t border-ivory/10 pt-6 text-[13px] text-ivory/40">
          © 2026 Mediverese. All rights reserved.
        </div>
      </div>
    </footer>
  )
}
