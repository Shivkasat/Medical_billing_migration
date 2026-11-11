import { AnimatePresence, motion, useReducedMotion, useScroll } from 'framer-motion'
import { Menu, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { APP_LOGIN_URL } from '../config'
import { useDialog } from '../dialog'
import { Logo } from './primitives'

const links = [
  { label: 'Home', href: '#home' },
  { label: 'Platform', href: '#platform' },
  { label: 'Features', href: '#features' },
  { label: 'Why Mediverse', href: '#why' },
  { label: 'Pricing', href: '#pricing' },
  { label: 'Contact', href: '#contact' },
]

const sectionIds = links.map((link) => link.href.slice(1))

function useActiveSection(ids: string[]): string {
  const [active, setActive] = useState(ids[0])
  useEffect(() => {
    const elements = ids
      .map((id) => document.getElementById(id))
      .filter((element): element is HTMLElement => element !== null)
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) setActive(entry.target.id)
        })
      },
      { rootMargin: '-40% 0px -55% 0px' },
    )
    elements.forEach((element) => observer.observe(element))
    return () => observer.disconnect()
  }, [ids])
  return active
}

export function Nav() {
  const { open } = useDialog()
  const reduce = useReducedMotion()
  const [scrolled, setScrolled] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const active = useActiveSection(sectionIds)
  const { scrollYProgress } = useScroll()

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24)
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  useEffect(() => {
    if (!menuOpen) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMenuOpen(false)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [menuOpen])

  useEffect(() => {
    const onResize = () => {
      if (window.innerWidth >= 1024) setMenuOpen(false)
    }
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])

  return (
    <header className="fixed inset-x-0 top-0 z-50 flex flex-col items-center px-3 pt-3 sm:px-5 sm:pt-4">
      <nav
        aria-label="Primary"
        className={`relative flex w-full max-w-[1120px] items-center justify-between overflow-hidden rounded-full border px-4 py-2.5 transition-all duration-500 ease-premium sm:px-5 ${
          scrolled || menuOpen
            ? 'border-line bg-ivory/85 shadow-soft backdrop-blur-xl'
            : 'border-transparent bg-transparent'
        }`}
      >
        {scrolled && !reduce ? (
          <motion.span
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-6 bottom-0 h-[1.5px] origin-left bg-forest/35"
            style={{ scaleX: scrollYProgress }}
          />
        ) : null}

        <a href="#home" aria-label="Mediverse home" onClick={() => setMenuOpen(false)}>
          <Logo />
        </a>

        <ul className="hidden items-center gap-1 lg:flex">
          {links.map((link) => {
            const on = active === link.href.slice(1)
            return (
              <li key={link.href}>
                <a
                  href={link.href}
                  className={`relative rounded-full px-3.5 py-2 text-[14px] font-medium transition-colors duration-300 ${
                    on ? 'text-forest' : 'text-ink/65 hover:text-ink'
                  }`}
                >
                  {link.label}
                  {on ? (
                    <motion.span
                      layoutId="nav-dot"
                      className="absolute inset-x-3.5 -bottom-0.5 h-px bg-forest"
                      transition={{ type: 'spring', stiffness: 380, damping: 32 }}
                    />
                  ) : null}
                </a>
              </li>
            )
          })}
        </ul>

        <div className="flex items-center gap-1 sm:gap-2">
          <a
            href={APP_LOGIN_URL}
            className="hidden rounded-full px-3.5 py-2.5 text-[14px] font-medium text-ink/65 transition hover:text-ink sm:inline-flex"
          >
            Log in
          </a>
          <button
            type="button"
            onClick={() => open('demo')}
            className="rounded-full bg-forest px-4 py-2.5 text-[13.5px] font-semibold text-ivory transition duration-300 hover:bg-deep sm:px-5 sm:text-[14px]"
          >
            Get a Demo
          </button>
          <button
            type="button"
            aria-label={menuOpen ? 'Close menu' : 'Open menu'}
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((value) => !value)}
            className="grid h-10 w-10 place-items-center rounded-full text-ink transition hover:bg-paper lg:hidden"
          >
            {menuOpen ? <X size={20} /> : <Menu size={20} />}
          </button>
        </div>
      </nav>

      <AnimatePresence>
        {menuOpen ? (
          <motion.div
            key="mobile-menu"
            className="mt-2 w-full max-w-[1120px] overflow-hidden rounded-[28px] border border-line bg-ivory/95 shadow-float backdrop-blur-xl lg:hidden"
            initial={reduce ? false : { opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.25, ease: [0.22, 1, 0.36, 1] }}
          >
            <ul className="flex flex-col p-3">
              {links.map((link) => (
                <li key={link.href}>
                  <a
                    href={link.href}
                    onClick={() => setMenuOpen(false)}
                    className={`block rounded-2xl px-4 py-3.5 text-[17px] font-medium ${
                      active === link.href.slice(1) ? 'bg-paper text-forest' : 'text-ink'
                    }`}
                  >
                    {link.label}
                  </a>
                </li>
              ))}
              <li className="mt-1 border-t border-line pt-2">
                <a href={APP_LOGIN_URL} className="block rounded-2xl px-4 py-3 text-[16px] font-medium text-ink">
                  Log in to workspace
                </a>
              </li>
            </ul>
          </motion.div>
        ) : null}
      </AnimatePresence>
    </header>
  )
}
