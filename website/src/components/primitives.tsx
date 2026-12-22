import type { ReactNode } from 'react'

/* ------------------------------------------------------------------ */
/* Brand                                                               */
/* ------------------------------------------------------------------ */

export function LogoMark({ size = 32 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <rect width="32" height="32" rx="9" fill="#174B3B" />
      <path d="M9 22V11.5L16 18l7-6.5V22" stroke="#FAFAF8" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="24" cy="8" r="2" fill="#A7B8A8" />
    </svg>
  )
}

export function Logo({ dark = false }: { dark?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <LogoMark size={30} />
      <span className={`text-[15px] font-bold tracking-[0.22em] ${dark ? 'text-ivory' : 'text-ink'}`}>Mediverese</span>
    </span>
  )
}

/* ------------------------------------------------------------------ */
/* Buttons                                                             */
/* ------------------------------------------------------------------ */

type BtnVariant = 'solid' | 'outline' | 'light' | 'outlineLight'

const btnBase =
  'inline-flex items-center justify-center gap-2 rounded-full px-6 py-3.5 text-[15px] font-semibold transition duration-300 ease-premium active:scale-[0.98]'

const btnVariants: Record<BtnVariant, string> = {
  solid: 'bg-forest text-ivory hover:bg-deep shadow-[0_10px_24px_-10px_rgba(23,75,59,0.7)]',
  outline: 'border border-ink/15 text-ink hover:border-forest hover:text-forest',
  light: 'bg-ivory text-deep hover:bg-white',
  outlineLight: 'border border-ivory/25 text-ivory hover:border-ivory/70',
}

export function Btn({
  variant = 'solid',
  href,
  onClick,
  children,
  className = '',
}: {
  variant?: BtnVariant
  href?: string
  onClick?: () => void
  children: ReactNode
  className?: string
}) {
  const cls = `${btnBase} ${btnVariants[variant]} ${className}`
  if (href) {
    return (
      <a href={href} className={cls}>
        {children}
      </a>
    )
  }
  return (
    <button type="button" onClick={onClick} className={cls}>
      {children}
    </button>
  )
}
