import { useEffect, useMemo, useRef, useState, type CSSProperties, type FormEvent, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { errorMessage } from "../lib/api";
import { fc } from "../lib/format";
import { getSfBranch, setSfBranch } from "./branch";
import { useCart } from "./cart";
import "./storefront.css";
import type { HomeData, PlacedOrder, ProductPage, Quote, Route, SfProduct, StoreApi, StoreSettings, TrackResponse } from "./types";

// The whole customer-facing UI. It only talks to a StoreApi, so the SAME component renders the real site (publicApi, hostname-resolved)
// and the owner's live preview (previewApi + `override` = unsaved form values, read-only). Prices shown here always come from the server.

const THEME_COLORS: Record<string, { primary: string; accent: string }> = {
  modern_green: { primary: "#198754", accent: "#ffc107" },
  professional_blue: { primary: "#0d6efd", accent: "#20c997" },
  minimal_white: { primary: "#212529", accent: "#6c757d" },
};

export function newKey(): string {
  const c = typeof crypto !== "undefined" ? crypto : undefined;
  if (c && "randomUUID" in c) return c.randomUUID().replace(/-/g, "");
  return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
}

interface Props {
  api: StoreApi;
  route: Route;
  onNavigate: (r: Route) => void;
  override?: Partial<StoreSettings>;
  reloadKey?: number;
}

// One shared website, several branches: the customer picks where to shop; stock, availability and the order are for that branch.
function BranchPicker({ api }: { api: StoreApi }) {
  const qc = useQueryClient();
  const res = useQuery({ queryKey: ["sf", "branches"], queryFn: () => api.branches!(), enabled: !!api.branches });
  if (!res.data || res.data.branches.length < 2) return null;
  const { branches, default_branch_id } = res.data;
  const saved = getSfBranch();
  const current = branches.some((b) => b.id === saved) ? (saved as number) : default_branch_id;
  return (
    <label style={{ marginRight: 12 }}>
      📍 Shopping at{" "}
      <select
        aria-label="Choose branch"
        value={current}
        onChange={(e) => {
          setSfBranch(Number(e.target.value));
          void qc.invalidateQueries({ predicate: (q) => q.queryKey[0] === "sf" && q.queryKey[1] !== "branches" });
        }}
      >
        {branches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
      </select>
    </label>
  );
}

export default function StorefrontShell({ api, route, onNavigate, override, reloadKey = 0 }: Props) {
  const home = useQuery({ queryKey: ["sf", "home", api.preview, reloadKey], queryFn: () => api.home() });
  const cart = useCart(!api.preview);
  const [search, setSearch] = useState("");

  const store: StoreSettings | null = home.data ? { ...home.data.store, ...(override ?? {}) } : null;
  const style = useMemo(() => {
    if (!store) return {};
    const t = THEME_COLORS[store.theme] ?? THEME_COLORS.modern_green;
    return { "--sf-primary": store.primary_color || t.primary, "--sf-accent": store.accent_color || t.accent } as CSSProperties;
  }, [store]);

  if (home.isLoading) {
    return (
      <div className="sf-root"><div className="sf-wrap" style={{ paddingTop: 24 }}>
        <div className="sf-skel" style={{ height: 56, marginBottom: 18 }} />
        <div className="sf-skel" style={{ height: 190, marginBottom: 22 }} />
        <div className="sf-grid">{Array.from({ length: 6 }, (_, i) => <div key={i} className="sf-skel" style={{ height: 250 }} />)}</div>
      </div></div>
    );
  }
  if (home.isError || !store || !home.data) {
    return (
      <div className="sf-root"><div className="sf-wrap py-5 text-center">
        <h2 className="mb-2">Store not available</h2>
        <p className="sf-muted">{home.isError ? errorMessage(home.error) : "This store is not available right now."}</p>
      </div></div>
    );
  }
  const data = home.data;
  const go = (r: Route) => { onNavigate(r); if (typeof window !== "undefined" && !api.preview) window.scrollTo(0, 0); };

  return (
    <div className={`sf-root sf-theme-${store.theme}`} style={style}>
      <header className="sf-header">
        <div className="sf-topstrip"><div className="sf-wrap">
          <span>{store.delivery_enabled && store.pickup_enabled ? "Home delivery & store pickup" : store.delivery_enabled ? "Home delivery available" : "Store pickup available"} · Pay on {store.delivery_enabled ? "delivery" : "pickup"}</span>
          <span>
            <BranchPicker api={api} />
            {store.phone && <span> 📞 {store.phone}</span>}
          </span>
        </div></div>
        <div className="sf-wrap sf-mainbar">
          <button type="button" className="sf-brand" onClick={() => go({ name: "home" })}>
            {store.logo_url ? <img src={store.logo_url} alt="" /> : <span className="sf-brand-mark">{(store.store_name[0] || "S").toUpperCase()}</span>}
            <span className="sf-brand-name">{store.store_name}</span>
          </button>
          <form className="sf-search" onSubmit={(e) => { e.preventDefault(); go({ name: "catalog", q: search.trim() }); }}>
            <span className="sf-search-ico">🔍</span>
            <input className="sf-input" placeholder="Search medicines and health products" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search" />
            <button type="submit" className="sf-btn sf-search-btn">Search</button>
          </form>
          <nav className="sf-nav">
            <button type="button" onClick={() => go({ name: "contact" })}>Contact</button>
            {!api.preview && <button type="button" className="sf-cartbtn" onClick={() => go({ name: "cart" })}>🛒 Cart{cart.count ? ` (${cart.count})` : ""}</button>}
          </nav>
        </div>
        {data.categories.length > 0 && (
          <div className="sf-catbar"><div className="sf-wrap">
            <button type="button" onClick={() => go({ name: "catalog" })}>All products</button>
            {data.categories.map((c) => <button key={c.name} type="button" onClick={() => go({ name: "catalog", category: c.name })}>{c.name}</button>)}
          </div></div>
        )}
      </header>

      <main className="sf-wrap" style={{ paddingBottom: 12 }}>
        {route.name === "home" && <HomePage data={data} store={store} api={api} go={go} cart={cart} />}
        {route.name === "catalog" && <CatalogPage key={`${route.q ?? ""}|${route.category ?? ""}`} data={data} store={store} api={api} go={go} cart={cart} q={route.q ?? ""} category={route.category ?? ""} />}
        {route.name === "product" && <ProductPageView id={route.id} store={store} api={api} go={go} cart={cart} />}
        {route.name === "cart" && <CartPage store={store} api={api} go={go} cart={cart} />}
        {route.name === "checkout" && <CheckoutPage store={store} api={api} go={go} cart={cart} />}
        {route.name === "order" && <OrderPage number={route.number} token={route.token} api={api} go={go} />}
        {route.name === "contact" && <ContactPage store={store} api={api} />}
      </main>

      {!api.preview && cart.count > 0 && route.name !== "cart" && route.name !== "checkout" && route.name !== "order" && (
        <button type="button" className="sf-float-cart" onClick={() => go({ name: "cart" })}>🛒 {cart.count} item{cart.count > 1 ? "s" : ""} · View cart</button>
      )}
      <footer className="sf-footer">
        <div className="sf-wrap">
          <div className="sf-footer-grid">
            <div>
              <h4>{store.store_name}</h4>
              {store.tagline && <div style={{ fontSize: ".88rem" }}>{store.tagline}</div>}
              {store.address && <div style={{ fontSize: ".88rem", marginTop: 6 }}>📍 {store.address}</div>}
              {store.phone && <div style={{ fontSize: ".88rem" }}>📞 {store.phone}</div>}
            </div>
            <div>
              <h4>Quick links</h4>
              <button type="button" className="sf-flink" onClick={() => go({ name: "home" })}>Home</button>
              <button type="button" className="sf-flink" onClick={() => go({ name: "catalog" })}>All products</button>
              <button type="button" className="sf-flink" onClick={() => go({ name: "contact" })}>Contact us</button>
            </div>
            <div>
              <h4>Opening hours</h4>
              <div style={{ whiteSpace: "pre-line", fontSize: ".88rem" }}>{store.opening_hours || "Please call the store to confirm timings."}</div>
            </div>
          </div>
          <div className="sf-legal">Prescription medicines are supplied only against a valid prescription. Prices include applicable taxes. Payment is made to the store on delivery / pickup.</div>
        </div>
      </footer>
    </div>
  );
}

type Cart = ReturnType<typeof useCart>;
interface PageProps { store: StoreSettings; api: StoreApi; go: (r: Route) => void; cart: Cart }

// ── product pieces ──────────────────────────────────────────────────────────

function Availability({ p, show }: { p: SfProduct; show: boolean }) {
  if (!show && p.availability !== "out_of_stock") return null;
  const map = { in_stock: ["In stock", "sf-in"], low_stock: ["Only a few left", "sf-low"], out_of_stock: ["Out of stock", "sf-out"] } as const;
  const [label, cls] = map[p.availability];
  return <span className={`sf-muted ${cls}`}>{label}</span>;
}

function Price({ p }: { p: SfProduct }) {
  return p.offer_price
    ? <span className="sf-price"><span className="sf-old">{fc(p.price)}</span>{fc(p.offer_price)}{p.discount_pct > 0 && <span className="sf-off">{p.discount_pct}% off</span>}</span>
    : <span className="sf-price">{fc(p.price)}</span>;
}

function Thumb({ p, big }: { p: SfProduct; big?: boolean }) {
  return (
    <div className={`sf-thumb${big ? " sf-thumb-big" : ""}`}>
      {p.image_url ? <img src={p.image_url} alt={p.name} loading="lazy" /> : <span className="sf-thumb-ph">{(p.name[0] || "?").toUpperCase()}</span>}
      {p.discount_pct > 0 && <span className="sf-ribbon">{p.discount_pct}% OFF</span>}
      {p.requires_prescription && <span className="sf-rx">Rx</span>}
    </div>
  );
}

function ProductCard({ p, store, api, go, cart }: PageProps & { p: SfProduct }) {
  const inCart = cart.items.find((i) => i.product_id === p.id);
  const canBuy = !api.preview && p.availability !== "out_of_stock" && !p.enquiry_only;
  const open = () => api.product && go({ name: "product", id: p.id });
  return (
    <div className="sf-pcard">
      <div onClick={open} style={{ cursor: api.product ? "pointer" : "default" }}><Thumb p={p} /></div>
      <div className="sf-pname" onClick={open} style={{ cursor: api.product ? "pointer" : "default" }}>{p.name}</div>
      <div className="sf-muted sf-clamp1">{[p.brand, p.pack_size].filter(Boolean).join(" · ")}</div>
      {p.offer_title && <span className="sf-badge align-self-start">{p.offer_title}</span>}
      <Price p={p} />
      <Availability p={p} show={store.show_availability} />
      <div className="mt-auto pt-1">
        {inCart && canBuy ? (
          <div className="sf-stepper">
            <button type="button" onClick={() => cart.setQty(p.id, inCart.quantity - 1)} aria-label="Less">−</button>
            <span>{inCart.quantity}</span>
            <button type="button" disabled={inCart.quantity >= p.max_qty} onClick={() => cart.setQty(p.id, inCart.quantity + 1)} aria-label="More">+</button>
          </div>
        ) : canBuy ? (
          <button type="button" className="sf-btn sf-btn-outline w-100" onClick={() => cart.add({ product_id: p.id, name: p.name })}>ADD</button>
        ) : (
          <button type="button" className="sf-btn sf-btn-outline w-100" disabled={api.preview || p.availability === "out_of_stock"} onClick={open}>
            {p.enquiry_only ? "Prescription needed" : p.availability === "out_of_stock" ? "Out of stock" : "ADD"}
          </button>
        )}
      </div>
    </div>
  );
}

function Grid(props: PageProps & { products: SfProduct[] }) {
  if (!props.products.length) return <p className="sf-muted">No products to show yet.</p>;
  return <div className="sf-grid">{props.products.map((p) => <ProductCard key={p.id} {...props} p={p} />)}</div>;
}

/** Horizontal scrolling shelf (like a "Trending now" row): swipe on phones, arrow buttons on desktop. */
function Shelf({ title, onAll, products, ...rest }: PageProps & { title: string; onAll?: () => void; products: SfProduct[] }) {
  const ref = useRef<HTMLDivElement>(null);
  if (!products.length) return null;
  const scroll = (dir: number) => ref.current?.scrollBy({ left: dir * (ref.current.clientWidth * 0.8), behavior: "smooth" });
  return (
    <section className="sf-section">
      <div className="sf-sechead"><h2>{title}</h2>{onAll && <button type="button" className="sf-seeall" onClick={onAll}>See all ›</button>}</div>
      <div className="sf-shelfwrap">
        <button type="button" className="sf-arrow sf-arrow-l" onClick={() => scroll(-1)} aria-label="Scroll left">‹</button>
        <div className="sf-shelf" ref={ref}>{products.map((p) => <ProductCard key={p.id} {...rest} p={p} />)}</div>
        <button type="button" className="sf-arrow sf-arrow-r" onClick={() => scroll(1)} aria-label="Scroll right">›</button>
      </div>
    </section>
  );
}

// ── home (three layouts) ────────────────────────────────────────────────────

/** Top of the home page. Banner images -> moving carousel; none -> a branded header. (The owner can switch the whole banner off.) */
function Hero({ store, go }: { store: StoreSettings; go: (r: Route) => void }) {
  const [i, setI] = useState(0);
  const [paused, setPaused] = useState(false);
  const n = store.banner_urls.length;
  useEffect(() => {
    if (n < 2 || paused || !store.banner_autoplay) return;
    const h = window.setInterval(() => setI((x) => (x + 1) % n), 4500);
    return () => window.clearInterval(h);
  }, [n, paused, store.banner_autoplay]);
  if (!n) {
    return (
      <section className="sf-hero">
        <h1>{store.store_name}</h1>
        {store.tagline && <p>{store.tagline}</p>}
        <div className="sf-hero-pills">
          {store.delivery_enabled && <span>🚚 Home delivery</span>}
          {store.pickup_enabled && <span>🏬 Store pickup</span>}
          <span>💵 Pay on {store.delivery_enabled ? "delivery" : "pickup"}</span>
        </div>
        <div className="sf-hero-cta"><button type="button" className="sf-btn sf-btn-light" onClick={() => go({ name: "catalog" })}>Shop now →</button></div>
      </section>
    );
  }
  const cur = i % n;
  return (
    <section className="sf-carousel" aria-roledescription="carousel">
      <div className="sf-slides" style={{ transform: `translateX(-${cur * 100}%)` }}>
        {store.banner_urls.map((u, k) => <div className="sf-slide" key={k}><img src={u} alt="" loading={k === 0 ? "eager" : "lazy"} /></div>)}
      </div>
      {n > 1 && <>
        <button type="button" className="sf-cbtn sf-cbtn-l" onClick={() => setI((cur + n - 1) % n)} aria-label="Previous banner">‹</button>
        <button type="button" className="sf-cbtn sf-cbtn-r" onClick={() => setI((cur + 1) % n)} aria-label="Next banner">›</button>
        <div className="sf-dots">
          {store.banner_urls.map((_, k) => <button key={k} type="button" className={k === cur ? "on" : ""} onClick={() => setI(k)} aria-label={`Banner ${k + 1}`} />)}
          {store.banner_autoplay && <button type="button" className="sf-pause" onClick={() => setPaused(!paused)} aria-label={paused ? "Play" : "Pause"}>{paused ? "▶" : "❚❚"}</button>}
        </div>
      </>}
    </section>
  );
}

/** "About the store": description, address, hours, contact. Shown when the owner filled something in and left it on. */
function About({ store, api }: { store: StoreSettings; api: StoreApi }) {
  const [err, setErr] = useState("");
  if (!store.show_about || !(store.description || store.opening_hours || store.address)) return null;
  async function wa() {
    try { const r = await api.whatsappLink!({}); window.open(r.url, "_blank", "noopener"); } catch (e) { setErr(errorMessage(e)); }
  }
  return (
    <section className="sf-section">
      <div className="sf-aboutcard">
        <div>
          <h2>About {store.store_name}</h2>
          {store.description ? <p style={{ whiteSpace: "pre-line", margin: 0 }}>{store.description}</p> : <p className="sf-muted">Visit us or order online for delivery / pickup.</p>}
          {store.whatsapp_enabled && api.whatsappLink && <button type="button" className="sf-btn sf-btn-wa mt-3" onClick={wa}>💬 Chat on WhatsApp</button>}
          {err && <div className="sf-error mt-2">{err}</div>}
        </div>
        <div className="sf-about-side">
          {store.address && <div className="sf-about-row"><span>📍</span><span>{store.address}</span></div>}
          {store.phone && <div className="sf-about-row"><span>📞</span><span>{store.phone}</span></div>}
          {store.email && <div className="sf-about-row"><span>✉️</span><span>{store.email}</span></div>}
          {store.opening_hours && <div className="sf-about-row"><span>🕒</span><span style={{ whiteSpace: "pre-line" }}>{store.opening_hours}</span></div>}
        </div>
      </div>
    </section>
  );
}

function Trust({ store }: { store: StoreSettings }) {
  const items = [
    store.delivery_enabled && ["🚚", "Home delivery"], store.pickup_enabled && ["🏬", "Store pickup"],
    ["💵", "Pay on " + (store.delivery_enabled ? "delivery" : "pickup")], store.whatsapp_enabled && ["💬", "WhatsApp support"],
  ].filter(Boolean) as string[][];
  return <div className="sf-trust">{items.map(([ic, t]) => <div key={t}><span>{ic}</span>{t}</div>)}</div>;
}

function Offers({ data, go }: { data: HomeData; go: (r: Route) => void }) {
  if (!data.offers.length) return null;
  return (
    <section className="sf-section">
      <div className="sf-sechead"><h2>Offers for you</h2></div>
      <div className="sf-offers">
        {data.offers.map((o) => (
          <div key={o.id} className="sf-offer">
            <div className="sf-offer-big">{o.discount_type === "percent" ? `${Number(o.discount_value)}% OFF` : `₹${Number(o.discount_value)} OFF`}</div>
            <strong>{o.title}</strong>
            {o.description && <div className="sf-muted">{o.description}</div>}
            {o.ends_on && <div className="sf-muted">Valid till {o.ends_on}</div>}
            {o.applies_to === "categories" && o.categories.slice(0, 2).map((c) => <button key={c} type="button" className="sf-chip me-1 mt-1" onClick={() => go({ name: "catalog", category: c })}>{c}</button>)}
          </div>
        ))}
      </div>
    </section>
  );
}

function CategoryTiles({ data, go, big }: { data: HomeData; go: (r: Route) => void; big?: boolean }) {
  if (!data.categories.length) return null;
  return (
    <section className="sf-section">
      <div className="sf-sechead"><h2>Popular categories</h2></div>
      <div className={`sf-tiles${big ? " sf-tiles-big" : ""}`}>
        {data.categories.map((c) => (
          <button key={c.name} type="button" className="sf-tile" onClick={() => go({ name: "catalog", category: c.name })}>
            <span className="sf-tile-img">{c.image_url ? <img src={c.image_url} alt="" loading="lazy" /> : <b>{(c.name[0] || "?").toUpperCase()}</b>}</span>
            <span className="sf-tile-name">{c.name}</span>
          </button>
        ))}
      </div>
    </section>
  );
}

function HomePage({ data, store, api, go, cart }: PageProps & { data: HomeData }) {
  const p = { store, api, go, cart };
  const showOffers = store.offers_enabled && data.offers.length > 0;
  const trending = <Shelf key="tr" {...p} title="Trending now" products={data.trending} onAll={() => go({ name: "catalog" })} />;
  const deals = <Shelf key="dl" {...p} title="Best offers" products={data.deals} />;
  const rows = data.category_rows.map((r) => <Shelf key={`c-${r.name}`} {...p} title={r.name} products={r.products} onAll={() => go({ name: "catalog", category: r.name })} />);
  const allGrid = (
    <section className="sf-section" key="all">
      <div className="sf-sechead"><h2>All products</h2><button type="button" className="sf-seeall" onClick={() => go({ name: "catalog" })}>See all ({data.total_products}) ›</button></div>
      <Grid {...p} products={data.products} />
    </section>
  );
  const offers = showOffers ? <Offers key="of" data={data} go={go} /> : null;
  const sections: ReactNode[] =
    store.layout === "offers_first" ? [offers, deals, trending, <CategoryTiles key="ct" data={data} go={go} />, ...rows]
    : store.layout === "category_first" ? [<CategoryTiles key="ct" data={data} go={go} big />, ...rows, trending, offers]
    : [<CategoryTiles key="ct" data={data} go={go} />, trending, allGrid, deals, offers];
  return (<>{store.show_banner && <><Hero store={store} go={go} /><Trust store={store} /></>}{sections}<About store={store} api={api} /></>);
}

// ── catalogue ───────────────────────────────────────────────────────────────

function CatalogPage({ data, store, api, go, cart, q, category }: PageProps & { data: HomeData; q: string; category: string }) {
  const [page, setPage] = useState(1);
  const [rows, setRows] = useState<SfProduct[]>([]);
  const res = useQuery<ProductPage>({ queryKey: ["sf", "products", api.preview, q, category, page], queryFn: () => api.products({ q, category, page }) });
  useEffect(() => {
    if (res.data) setRows((cur) => (res.data.page === 1 ? res.data.products : [...cur, ...res.data.products]));
  }, [res.data]);
  const total = res.data?.total ?? 0;
  return (
    <section className="sf-section">
      <h2>{q ? `Results for “${q}”` : category || "All products"}</h2>
      <div className="sf-chips mb-3">
        <button type="button" className={`sf-chip${!category ? " active" : ""}`} onClick={() => go({ name: "catalog", q })}>All</button>
        {data.categories.map((c) => <button key={c.name} type="button" className={`sf-chip${category.toLowerCase() === c.name.toLowerCase() ? " active" : ""}`} onClick={() => go({ name: "catalog", q, category: c.name })}>{c.name}</button>)}
      </div>
      {res.isError && <div className="sf-error">{errorMessage(res.error)}</div>}
      <Grid store={store} api={api} go={go} cart={cart} products={rows} />
      {rows.length < total && <div className="text-center mt-3"><button type="button" className="sf-btn sf-btn-outline" disabled={res.isFetching} onClick={() => setPage((x) => x + 1)}>Load more</button></div>}
    </section>
  );
}

function ProductPageView({ id, store, api, go, cart }: PageProps & { id: number }) {
  const res = useQuery({ queryKey: ["sf", "product", id], queryFn: () => api.product!(id) });
  const [qty, setQty] = useState(1);
  const [waErr, setWaErr] = useState("");
  if (res.isLoading) return <div className="sf-skel" style={{ height: 320, margin: "24px 0" }} />;
  if (res.isError || !res.data) return <div className="py-4"><div className="sf-error">{res.isError ? errorMessage(res.error) : "Product not found."}</div></div>;
  const p = res.data.product;
  const canBuy = p.availability !== "out_of_stock" && !p.enquiry_only;
  async function enquire() {
    try { const r = await api.whatsappLink!({ product_id: p.id }); window.open(r.url, "_blank", "noopener"); } catch (e) { setWaErr(errorMessage(e)); }
  }
  return (
    <section className="sf-section">
      <button type="button" className="sf-chip mb-3" onClick={() => go({ name: "catalog", category: p.category })}>← Back</button>
      <div className="sf-pdp">
        <div className="sf-card" style={{ padding: 12 }}><Thumb p={p} big /></div>
        <div className="sf-card">
          <div className="sf-muted">{[p.brand, p.category].filter(Boolean).join(" · ")}</div>
          <h1 className="sf-pdp-title">{p.name}</h1>
          {p.pack_size && <div className="sf-muted">{p.pack_size}</div>}
          {p.offer_title && <span className="sf-badge align-self-start">{p.offer_title}</span>}
          <div className="sf-pdp-price"><Price p={p} /></div>
          <div className="sf-muted">Inclusive of all taxes</div>
          <Availability p={p} show />
          {p.requires_prescription && <div className="sf-note">Prescription required. {p.enquiry_only ? "This medicine cannot be ordered online — please contact the store." : "You will need to show a valid prescription at delivery / pickup."}</div>}
          {canBuy && (
            <div className="d-flex gap-2 align-items-center mt-2">
              <span className="sf-qty"><button type="button" onClick={() => setQty(Math.max(1, qty - 1))}>−</button><span>{qty}</span><button type="button" onClick={() => setQty(Math.min(p.max_qty, qty + 1))}>+</button></span>
              <button type="button" className="sf-btn" onClick={() => { cart.add({ product_id: p.id, name: p.name }, qty); go({ name: "cart" }); }}>Add to cart</button>
            </div>
          )}
          {store.whatsapp_enabled && api.whatsappLink && <button type="button" className="sf-btn sf-btn-wa align-self-start" onClick={enquire}>💬 Enquire on WhatsApp</button>}
          {waErr && <div className="sf-error">{waErr}</div>}
          <div className="sf-pdp-points">
            {store.delivery_enabled && <div>🚚 Home delivery available</div>}
            {store.pickup_enabled && <div>🏬 Store pickup available</div>}
            <div>💵 Pay when you receive your order</div>
          </div>
        </div>
      </div>
    </section>
  );
}

// ── cart & checkout ─────────────────────────────────────────────────────────

function useQuote(api: StoreApi, cart: Cart, fulfilment: "delivery" | "pickup") {
  const key = JSON.stringify(cart.items.map((i) => [i.product_id, i.quantity]));
  return useQuery<Quote>({
    queryKey: ["sf", "quote", key, fulfilment],
    queryFn: () => api.quote!(cart.items.map((i) => ({ product_id: i.product_id, quantity: i.quantity })), fulfilment),
    enabled: cart.items.length > 0 && !!api.quote,
  });
}

function defaultFulfilment(store: StoreSettings): "delivery" | "pickup" {
  return store.pickup_enabled ? "pickup" : "delivery";
}

function CartPage({ store, api, go, cart }: PageProps) {
  const quote = useQuote(api, cart, defaultFulfilment(store));
  const [waErr, setWaErr] = useState("");
  if (!cart.items.length) return <section className="sf-section text-center py-4"><h2>Your cart is empty</h2><button type="button" className="sf-btn" onClick={() => go({ name: "catalog" })}>Browse products</button></section>;
  const q = quote.data;
  async function viaWhatsApp() {
    try { const r = await api.whatsappLink!({ items: cart.items.map((i) => ({ product_id: i.product_id, quantity: i.quantity })) }); window.open(r.url, "_blank", "noopener"); } catch (e) { setWaErr(errorMessage(e)); }
  }
  return (
    <section className="sf-section">
      <h2>Your cart</h2>
      {quote.isError && <div className="sf-error mb-2">{errorMessage(quote.error)}</div>}
      <div className="sf-card">
        <table className="sf-table"><tbody>
          {cart.items.map((i) => {
            const line = q?.lines.find((l) => l.product_id === i.product_id);
            return (
              <tr key={i.product_id}>
                <td>{line?.name ?? i.name}{line?.offer_title && <div><span className="sf-badge">{line.offer_title}</span></div>}</td>
                <td><span className="sf-qty"><button type="button" onClick={() => cart.setQty(i.product_id, i.quantity - 1)}>−</button><span>{i.quantity}</span><button type="button" onClick={() => cart.setQty(i.product_id, i.quantity + 1)}>+</button></span></td>
                <td className="text-end">{line ? fc(line.line_total) : "…"}</td>
                <td><button type="button" className="btn btn-sm" aria-label="Remove" onClick={() => cart.setQty(i.product_id, 0)}>✕</button></td>
              </tr>);
          })}
        </tbody></table>
        {q && <>
          {q.issues.map((x, k) => <div key={k} className="sf-error mt-2">{x.message}</div>)}
          <div className="text-end mt-2">
            <div className="sf-muted">Subtotal {fc(q.totals.subtotal)}</div>
            {Number(q.totals.discount_total) > 0 && <div className="sf-muted">Offers −{fc(q.totals.discount_total)}</div>}
            <div className="sf-price" style={{ fontSize: "1.15rem" }}>Total {fc(q.totals.grand_total)}</div>
            <div className="sf-muted">Delivery charges (if any) are added at checkout.</div>
          </div>
        </>}
        <div className="d-flex gap-2 flex-wrap mt-3">
          <button type="button" className="sf-btn" disabled={!q || !q.ok} onClick={() => go({ name: "checkout" })}>Checkout</button>
          {store.whatsapp_enabled && api.whatsappLink && <button type="button" className="sf-btn sf-btn-wa" onClick={viaWhatsApp}>Order via WhatsApp</button>}
        </div>
        {waErr && <div className="sf-error mt-2">{waErr}</div>}
      </div>
    </section>
  );
}

function CheckoutPage({ store, api, go, cart }: PageProps) {
  const [fulfil, setFulfil] = useState<"delivery" | "pickup">(defaultFulfilment(store));
  const [f, setF] = useState({ name: "", phone: "", address: "", pincode: "", notes: "", rx: false });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const keyRef = useRef(newKey());   // one key per checkout attempt: a double click / retry returns the SAME order
  const quote = useQuote(api, cart, fulfil);
  const q = quote.data;
  const set = (k: keyof typeof f, v: string | boolean) => setF((cur) => ({ ...cur, [k]: v }));

  if (!cart.items.length) return <section className="sf-section text-center py-4"><h2>Your cart is empty</h2></section>;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setErr(""); setBusy(true);
    try {
      const r: PlacedOrder = await api.placeOrder!({
        idempotency_key: keyRef.current, items: cart.items.map((i) => ({ product_id: i.product_id, quantity: i.quantity })),
        fulfilment_type: fulfil, customer_name: f.name.trim(), customer_phone: f.phone.trim(), delivery_address: f.address.trim(),
        delivery_pincode: f.pincode.trim(), notes: f.notes.trim(), rx_acknowledged: f.rx,
      });
      cart.clear();
      go({ name: "order", number: r.order_number, token: r.token });
    } catch (ex) {
      setErr(errorMessage(ex));
      setBusy(false);
    }
  }

  return (
    <section className="sf-section">
      <h2>Checkout</h2>
      <div className="sf-note mb-3">No online payment. Pay the store directly when you receive or collect your order. The store will confirm your order first.</div>
      <form className="row g-3" onSubmit={submit}>
        <div className="col-12 col-md-7">
          <div className="sf-card">
            <div className="d-flex gap-3 flex-wrap">
              {store.pickup_enabled && <label><input type="radio" checked={fulfil === "pickup"} onChange={() => setFulfil("pickup")} /> Store pickup</label>}
              {store.delivery_enabled && <label><input type="radio" checked={fulfil === "delivery"} onChange={() => setFulfil("delivery")} /> Home delivery</label>}
            </div>
            {fulfil === "pickup" && store.pickup_note && <div className="sf-muted">{store.pickup_note}</div>}
            {fulfil === "delivery" && store.delivery_note && <div className="sf-muted">{store.delivery_note}</div>}
            <input className="sf-input" placeholder="Your name" required minLength={2} maxLength={120} value={f.name} onChange={(e) => set("name", e.target.value)} />
            <input className="sf-input" placeholder="Mobile number" required inputMode="tel" maxLength={20} value={f.phone} onChange={(e) => set("phone", e.target.value)} />
            {fulfil === "delivery" && <>
              <textarea className="sf-input" placeholder="Full delivery address" required minLength={10} maxLength={500} rows={3} value={f.address} onChange={(e) => set("address", e.target.value)} />
              <input className="sf-input" placeholder="PIN code (optional)" maxLength={10} value={f.pincode} onChange={(e) => set("pincode", e.target.value)} />
            </>}
            <textarea className="sf-input" placeholder="Notes for the store (optional)" maxLength={500} rows={2} value={f.notes} onChange={(e) => set("notes", e.target.value)} />
            {q?.requires_prescription && <label className="sf-note"><input type="checkbox" checked={f.rx} onChange={(e) => set("rx", e.target.checked)} /> I will show a valid prescription for the prescription medicines (marked Rx) at {fulfil === "delivery" ? "delivery" : "pickup"}.</label>}
            <div className="sf-muted">Your name, number and address are used only to fulfil this order.</div>
          </div>
        </div>
        <div className="col-12 col-md-5">
          <div className="sf-card">
            <strong>Order summary</strong>
            {q?.lines.map((l) => <div key={l.product_id} className="d-flex justify-content-between"><span>{l.name} × {l.quantity}</span><span>{fc(l.line_total)}</span></div>)}
            {q && <>
              {q.issues.map((x, k) => <div key={k} className="sf-error">{x.message}</div>)}
              <hr className="my-1" />
              <div className="d-flex justify-content-between"><span>Subtotal</span><span>{fc(q.totals.subtotal)}</span></div>
              {Number(q.totals.discount_total) > 0 && <div className="d-flex justify-content-between"><span>Offers</span><span>−{fc(q.totals.discount_total)}</span></div>}
              {fulfil === "delivery" && <div className="d-flex justify-content-between"><span>Delivery</span><span>{Number(q.totals.delivery_fee) ? fc(q.totals.delivery_fee) : "Free"}</span></div>}
              <div className="d-flex justify-content-between sf-price"><span>Total (pay on {fulfil === "delivery" ? "delivery" : "pickup"})</span><span>{fc(q.totals.grand_total)}</span></div>
            </>}
            {err && <div className="sf-error">{err}</div>}
            <button type="submit" className="sf-btn" disabled={busy || !q || !q.ok || (q.requires_prescription && !f.rx)}>{busy ? "Placing order…" : "Place order"}</button>
          </div>
        </div>
      </form>
    </section>
  );
}

// ── order tracking ──────────────────────────────────────────────────────────

function OrderPage({ number, token, api, go }: { number: string; token: string; api: StoreApi; go: (r: Route) => void }) {
  const res = useQuery<TrackResponse>({ queryKey: ["sf", "order", number], queryFn: () => api.track!(number, token), refetchInterval: 30000 });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  if (res.isLoading) return <p className="sf-muted py-4">Loading…</p>;
  if (res.isError || !res.data) return <div className="py-4"><div className="sf-error">We could not find this order. Check the link you saved.</div></div>;
  const { order, store, whatsapp_url } = res.data;
  async function cancel() {
    if (!window.confirm("Cancel this order?")) return;
    setBusy(true); setErr("");
    try { await api.cancel!(number, token); await res.refetch(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  }
  return (
    <section className="sf-section">
      <div className="sf-card" style={{ maxWidth: 640 }}>
        <h2 className="mb-0">Order {order.order_number}</h2>
        <div><span className="sf-badge">{order.status_label}</span> <span className="sf-muted">{order.fulfilment_type === "delivery" ? "Home delivery" : "Store pickup"}</span></div>
        <div className="sf-note">Save this page link to track your order. Anyone with the link can view it. Pay the store directly on {order.fulfilment_type === "delivery" ? "delivery" : "pickup"}.</div>
        {order.rejection_reason && <div className="sf-error">Reason: {order.rejection_reason}</div>}
        {order.requires_prescription && <div className="sf-muted">Please keep your prescription ready.</div>}
        <table className="sf-table"><tbody>
          {order.items.map((i, k) => <tr key={k}><td>{i.name} × {i.quantity}</td><td className="text-end">{fc(i.line_total)}</td></tr>)}
          {Number(order.totals.discount_total) > 0 && <tr><td>Offers</td><td className="text-end">−{fc(order.totals.discount_total)}</td></tr>}
          {Number(order.totals.delivery_fee) > 0 && <tr><td>Delivery</td><td className="text-end">{fc(order.totals.delivery_fee)}</td></tr>}
          <tr><th>Total</th><th className="text-end">{fc(order.totals.grand_total)}</th></tr>
        </tbody></table>
        <div><strong>Progress</strong>{order.timeline.map((t, k) => <div key={k} className="sf-muted">• {t.label}{t.at ? ` — ${new Date(t.at).toLocaleString()}` : ""}</div>)}</div>
        {order.branch && <div className="sf-muted">{order.fulfilment_type === "delivery" ? "Dispatched from" : "Pick up from"}: {order.branch.name}{order.branch.address ? ` · ${order.branch.address}` : ""}{order.branch.phone ? ` · 📞 ${order.branch.phone}` : ""}</div>}
        <div className="sf-muted">Store: {store.name}{store.phone ? ` · 📞 ${store.phone}` : ""}{store.address ? ` · ${store.address}` : ""}</div>
        {err && <div className="sf-error">{err}</div>}
        <div className="d-flex gap-2 flex-wrap">
          <button type="button" className="sf-btn sf-btn-outline" onClick={() => res.refetch()}>Refresh status</button>
          {whatsapp_url && <a className="sf-btn sf-btn-wa text-decoration-none" href={whatsapp_url} target="_blank" rel="noopener noreferrer">Message store on WhatsApp</a>}
          {order.can_cancel && <button type="button" className="sf-btn sf-btn-outline" disabled={busy} onClick={cancel}>Cancel order</button>}
          <button type="button" className="sf-btn sf-btn-outline" onClick={() => go({ name: "catalog" })}>Continue shopping</button>
        </div>
      </div>
    </section>
  );
}

function ContactPage({ store, api }: { store: StoreSettings; api: StoreApi }) {
  const [waErr, setWaErr] = useState("");
  async function wa() {
    try { const r = await api.whatsappLink!({}); window.open(r.url, "_blank", "noopener"); } catch (e) { setWaErr(errorMessage(e)); }
  }
  return (
    <section className="sf-section">
      <h2>About &amp; contact</h2>
      <div className="sf-card" style={{ maxWidth: 640 }}>
        {store.description && <p style={{ whiteSpace: "pre-line" }}>{store.description}</p>}
        {store.address && <div>📍 {store.address}</div>}
        {store.phone && <div>📞 <a href={`tel:${store.phone}`}>{store.phone}</a></div>}
        {store.email && <div>✉️ {store.email}</div>}
        {store.opening_hours && <div><strong>Opening hours</strong><div style={{ whiteSpace: "pre-line" }}>{store.opening_hours}</div></div>}
        <div className="sf-muted">
          {store.pickup_enabled && "Store pickup available. "}
          {store.delivery_enabled && `Home delivery available${Number(store.delivery_fee) ? ` (₹${Number(store.delivery_fee)}${store.free_delivery_above ? `, free above ₹${Number(store.free_delivery_above)}` : ""})` : " (free)"}.`}
        </div>
        {store.whatsapp_enabled && api.whatsappLink && <button type="button" className="sf-btn sf-btn-wa align-self-start" onClick={wa}>Chat on WhatsApp</button>}
        {waErr && <div className="sf-error">{waErr}</div>}
      </div>
    </section>
  );
}
