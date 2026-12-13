import { useEffect, useRef, useState } from 'react'
import { motion, useReducedMotion, useScroll, useTransform } from 'framer-motion'
import { Reveal } from './ScrollStory'
import { ArrowDown, ArrowRight, Boxes, ChartNoAxesCombined, ClipboardList, Mail, Play, ReceiptText } from 'lucide-react'
import { DESKTOP_DOWNLOAD_VERSION, WINDOWS_DOWNLOAD_URL } from '../config'
import { useDialog } from '../dialog'

const screens = [
  { id: 'billing', title: 'Billing', icon: ReceiptText, headline: 'Keep the counter moving.', description: 'Find medicines, add them to the bill and print or share the invoice from the same workspace.' },
  { id: 'inventory', title: 'Inventory', icon: Boxes, headline: 'Know what is on the shelf.', description: 'Track stock, batches and expiry dates so you can see what needs attention before the next sale.' },
  { id: 'purchases', title: 'Purchases', icon: ClipboardList, headline: 'Record stock as it arrives.', description: 'Enter supplier bills and review purchase history alongside the inventory you sell from.' },
  { id: 'reports', title: 'Reports', icon: ChartNoAxesCombined, headline: 'See how the day went.', description: 'Review sales, payments, expenses and stock reports across your pharmacy.' },
  { id: 'reminders', title: 'Reminders', icon: Mail, headline: 'Follow up on outstanding bills.', description: 'Find customers with a balance, set reminder rules and review what has been sent.' },
] as const

const films = [
  { id: 'counter', title: 'From shelf to sale', description: 'Follow a sale at Greenleaf Pharmacy, from the first stock lookup to the finished invoice.' },
  { id: 'billing', title: 'Billing', description: 'Enter a customer, scan three items and open the finished invoice.' },
  { id: 'dashboard', title: 'Dashboard', description: 'Compare today, the last seven days and the month from one dashboard.' },
  { id: 'inventory', title: 'Inventory', description: 'Find a medicine, check the stock and filter down to products running low.' },
  { id: 'purchases', title: 'Purchases', description: 'Enter a supplier invoice number, a medicine line, its batch, expiry and rate.' },
  { id: 'reports', title: 'Reports', description: 'Switch between weekly and monthly sales, then open cash closing.' },
  { id: 'print', title: 'Bulk print', description: 'Select several invoices and open their combined print preview.' },
  { id: 'history', title: 'Invoice history', description: 'Search by invoice number and open a saved bill.' },
  { id: 'ledger', title: 'Customer ledger', description: 'Find a customer and open their account ledger.' },
  { id: 'expenses', title: 'Expenses', description: 'Open the expense form and enter a note and amount.' },
  { id: 'reminders', title: 'Reminders', description: 'Review outstanding balances and choose the timing for customer reminders.' },
  { id: 'website', title: 'Storefront', description: 'Try a theme and see how your storefront looks on a phone.' },
] as const

export function ProductHero() {
  const { open } = useDialog()
  const hero = useRef<HTMLElement>(null)
  const reduce = useReducedMotion()
  const { scrollYProgress } = useScroll({ target: hero, offset: ['start start', 'end start'] })
  const y = useTransform(scrollYProgress, [0, 1], [0, 55])
  return (
    <section ref={hero} id="home" className="product-hero on-dark">
      <div className="wrap product-hero-grid">
        <div className="product-hero-copy">
          <p className="story-eyebrow">A calmer day at the counter</p>
          <h1 className="display">Everything your pharmacy <em>runs on.</em></h1>
          <p>Bill quickly, track stock by batch and expiry, and close the day with the numbers in one place.</p>
          <div className="product-hero-actions">
            <button type="button" className="product-primary" onClick={() => open('demo')}>Book a demo <ArrowRight size={17} /></button>
            <a href={WINDOWS_DOWNLOAD_URL ?? '#platform'} className="product-secondary">
              {WINDOWS_DOWNLOAD_URL ? 'Download for Windows' : 'Watch the walkthrough'} <ArrowDown size={16} />
            </a>
          </div>
          {WINDOWS_DOWNLOAD_URL && (
            <p style={{ fontSize: '0.9rem', marginTop: '1rem' }}>
              Windows pilot {DESKTOP_DOWNLOAD_VERSION}{' · '}
              <a href="/downloads/pilot-guide.html" style={{ textDecoration: 'underline' }}>Installation guide</a>
            </p>
          )}
        </div>
        <motion.figure style={reduce ? undefined : { y }} initial={reduce ? false : { opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.9, ease: [0.22, 1, 0.36, 1] }} className="product-window hero-window">
          <figcaption><span>Mediverese</span><span>Sample pharmacy dashboard</span></figcaption>
          <img src="/product/dashboard.png" alt="Mediverese dashboard for the sample Greenleaf Pharmacy" width="1440" height="900" fetchPriority="high" />
        </motion.figure>
      </div>
      <div className="wrap hero-footnote"><span>One connected workspace.</span><a href="#platform">See how it flows <ArrowDown size={14} /></a></div>
    </section>
  )
}

export function ProductScreens() {
  const [selected, setSelected] = useState<(typeof screens)[number]>(screens[0])
  const section = useRef<HTMLElement>(null)
  useEffect(() => {
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          const next = screens.find((screen) => screen.id === entry.target.getAttribute('data-screen'))
          if (next) setSelected(next)
        }
      }
    }, { rootMargin: '-30% 0px -40% 0px', threshold: 0 })
    section.current?.querySelectorAll('[data-screen]').forEach((element) => observer.observe(element))
    return () => observer.disconnect()
  }, [])
  return (
    <section ref={section} id="features" className="product-tour wrap">
      <Reveal>
        <p className="story-eyebrow">The whole day. Beautifully connected.</p>
        <h2 className="display">From the first bill<br />to closing time.</h2>
        <p className="story-intro">Keep scrolling. See how each part of your pharmacy comes together.</p>
      </Reveal>
      <div className="story-workspace">
        <div className="story-steps">
          {screens.map((screen, index) => {
            const Icon = screen.icon
            return (
              <article key={screen.id} id={`flow-${screen.id}`} data-screen={screen.id} className={`story-step ${selected.id === screen.id ? 'is-current' : ''}`}>
                <Reveal>
                  <div className="story-step-label"><span>0{index + 1}</span><Icon size={17} />{screen.title}</div>
                  <h3 className="display">{screen.headline}</h3>
                  <p>{screen.description}</p>
                  <img className="story-mobile-screen" src={`/product/${screen.id}.png`} alt={`Mediverese ${screen.title} with sample data`} loading="lazy" width="1440" height="900" />
                </Reveal>
              </article>
            )
          })}
        </div>
        <div className="story-sticky-screen">
          <div className="story-screen-chrome"><span><i /><i /><i /></span><span>Mediverese / {selected.title}</span><span>Live workspace</span></div>
          <div className="story-screen-stack">
            {screens.map((screen) => <img key={screen.id} className={selected.id === screen.id ? 'is-current' : ''} src={`/product/${screen.id}.png`} alt={selected.id === screen.id ? `Mediverese ${screen.title} with sample data` : ''} aria-hidden={selected.id !== screen.id} width="1440" height="900" loading="lazy" />)}
          </div>
          <nav className="story-screen-nav" aria-label="Jump to a workflow">
            {screens.map((screen) => <a key={screen.id} href={`#flow-${screen.id}`} aria-current={selected.id === screen.id ? 'step' : undefined}>{screen.title}</a>)}
          </nav>
        </div>
      </div>
    </section>
  )
}

export function ProductWalkthrough() {
  const [film, setFilm] = useState<(typeof films)[number]>(films[0])
  const player = useRef<HTMLVideoElement>(null)
  const [playOnSelect, setPlayOnSelect] = useState(false)

  useEffect(() => {
    const video = player.current
    if (!video) return
    const request = new AbortController()
    const path = `/product/films/${film.id}.mp4`
    let objectUrl: string | undefined

    // Pages can return the entire clip for byte-range requests. A local
    // object URL lets the native player seek anywhere in the selected film.
    async function loadClip(element: HTMLVideoElement) {
      try {
        const response = await fetch(path, { signal: request.signal })
        if (!response.ok) throw new Error('Film unavailable')
        const clip = await response.blob()
        if (request.signal.aborted) return
        objectUrl = URL.createObjectURL(clip)
        element.src = objectUrl
      } catch {
        if (!request.signal.aborted) element.src = path
      }
    }
    void loadClip(video)
    return () => {
      request.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [film.id])

  function chooseFilm(next: (typeof films)[number]) {
    if (next.id === film.id && player.current) {
      if (!player.current.src) {
        setPlayOnSelect(true)
        return
      }
      player.current.currentTime = 0
      void player.current.play().catch(() => {
        // Native controls remain available if the browser requires another tap.
      })
    } else {
      setPlayOnSelect(true)
      setFilm(next)
    }
  }

  return (
    <section id="platform" className="product-walkthrough on-dark">
      <div className="wrap">
        <Reveal className="product-gallery-heading">
          <p className="story-eyebrow">A closer look</p>
          <h2 className="display">Inside Mediverese.</h2>
          <p>Watch a sale from start to finish at our sample pharmacy, or choose a workflow.</p>
        </Reveal>
        <Reveal className="product-gallery">
          <label className="product-film-picker">
            Choose a film
            <select value={film.id} onChange={(event) => {
              const next = films.find((item) => item.id === event.target.value)
              if (next) chooseFilm(next)
            }}>
              {films.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
            </select>
          </label>
          <div className="product-film-list" aria-label="Choose a workflow video">
            {films.map((item) => (
              <button key={item.id} type="button" aria-pressed={film.id === item.id} aria-controls="workflow-player" onClick={() => chooseFilm(item)}>
                <Play size={15} aria-hidden="true" /> {item.title}
              </button>
            ))}
          </div>
          <div className="product-film">
            <video id="workflow-player" ref={player} key={film.id} controls autoPlay={playOnSelect} playsInline preload="none" poster={`/product/films/${film.id}.jpg`} aria-label={`${film.title} workflow video`} width="1440" height="810">
            </video>
            <div className="product-film-caption" aria-live="polite">
              <h3>{film.title}</h3>
              <p>{film.description}</p>
            </div>
          </div>
        </Reveal>
      </div>
    </section>
  )
}
