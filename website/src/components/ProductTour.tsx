import { useEffect, useRef, useState } from 'react'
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
  return (
    <section id="home" className="product-hero on-dark">
      <div className="wrap product-hero-grid">
        <div className="product-hero-copy">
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
        <figure className="product-window hero-window">
          <figcaption><span>Mediverese</span><span>Sample pharmacy dashboard</span></figcaption>
          <img src="/product/dashboard.png" alt="Mediverese dashboard for the sample Greenleaf Pharmacy" width="1440" height="900" fetchPriority="high" />
        </figure>
      </div>
    </section>
  )
}

export function ProductScreens() {
  const [selected, setSelected] = useState<(typeof screens)[number]>(screens[0])
  return (
    <section id="features" className="product-tour wrap">
      <h2 className="display">From the first bill<br />to closing time.</h2>
      <div className="product-screen-buttons" aria-label="Choose an app screen">
        {screens.map((screen) => {
          const Icon = screen.icon
          return (
            <button key={screen.id} type="button" aria-pressed={selected.id === screen.id} onClick={() => setSelected(screen)}>
              <Icon size={18} aria-hidden="true" /> {screen.title}
            </button>
          )
        })}
      </div>
      <div className="product-screen-content" aria-live="polite">
        <div className="product-screen-copy">
          <h3 className="display">{selected.headline}</h3>
          <p>{selected.description}</p>
        </div>
        <img src={`/product/${selected.id}.png`} alt={`Actual Mediverese ${selected.title} screen with sample shop data`} width="1440" height="900" loading="lazy" />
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
        <div className="product-gallery-heading">
          <h2 className="display">Inside Mediverese.</h2>
          <p>Watch a sale from start to finish at our sample pharmacy, or choose a workflow.</p>
        </div>
        <div className="product-gallery">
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
        </div>
      </div>
    </section>
  )
}
