import { lazy, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import StorefrontShell from "../storefront/StorefrontShell";
import { previewApi } from "../storefront/storeApi";
import type { Route, StoreSettings } from "../storefront/types";
import { shrinkImage } from "../lib/image";
import { useToast } from "../ui/Toast";

// Config -> "Website": the website builder. API: routers/storefront_admin.py. View = settings.view, change = settings.edit.
// Editing works on a DRAFT; nothing is public until Publish. The live preview shows unsaved form values (read-only, no ordering).
const CatalogPane = lazy(() => import("./WebsiteCatalogPane"));
const CategoriesTab = lazy(() => import("./WebsiteCategoriesPane"));
const OffersPane = lazy(() => import("./WebsiteOffersPane"));
const OrdersPane = lazy(() => import("./WebsiteOrdersPane"));

export interface Settings {
  theme: StoreSettings["theme"]; layout: StoreSettings["layout"];
  store_name: string; tagline: string; description: string;
  logo_asset_id: number | null; banner_asset_ids: number[]; banner_autoplay: boolean; show_banner: boolean; show_about: boolean;
  primary_color: string; accent_color: string;
  phone: string; whatsapp_number: string; email: string; address: string; opening_hours: string;
  delivery_enabled: boolean; pickup_enabled: boolean; whatsapp_enabled: boolean; offers_enabled: boolean;
  delivery_fee: string; free_delivery_above: string | null; min_order_amount: string;
  delivery_note: string; pickup_note: string; show_availability: boolean; allow_rx_orders: boolean;
  meta_title: string; meta_description: string;
}
interface Domain { id: number; hostname: string; kind: string; status: string; url: string | null; verification_token: string | null; dns_help: string | null }
interface ConfigResponse {
  slug: string; status: "draft" | "published" | "unpublished"; published_at: string | null; settings: Settings;
  has_unpublished_changes: boolean; domains: Domain[]; base_domain: string | null; subdomain_preview: string | null;
  themes: Record<string, { label: string; primary: string; accent: string }>; layouts: Record<string, string>;
  assets: { id: number; kind: string; url: string }[];
}

type Tab = "design" | "business" | "selling" | "products" | "categories" | "offers" | "orders" | "publish";
const TABS: { id: Tab; label: string }[] = [
  { id: "design", label: "Design" }, { id: "business", label: "Store info" }, { id: "selling", label: "Selling & SEO" },
  { id: "products", label: "Products" }, { id: "categories", label: "Categories" }, { id: "offers", label: "Offers" }, { id: "orders", label: "Online orders" }, { id: "publish", label: "Publish" },
];
const DEVICES = [{ id: "desktop", label: "Desktop", w: "100%" }, { id: "tablet", label: "Tablet", w: "768px" }, { id: "mobile", label: "Mobile", w: "390px" }] as const;

export const CONFIG_KEY = ["website", "config"];

export default function WebsitePane() {
  const { can } = useAuth();
  const canEdit = can("website.edit");
  const toast = useToast();
  const qc = useQueryClient();
  const cfg = useQuery({ queryKey: CONFIG_KEY, queryFn: () => api.get<ConfigResponse>("/api/storefront/admin/config") });
  useToastOnError(cfg);
  const [tab, setTab] = useState<Tab>("design");
  const [form, setForm] = useState<Settings | null>(null);
  const [dirty, setDirty] = useState(false);
  const [device, setDevice] = useState<(typeof DEVICES)[number]["id"]>("desktop");
  const [route, setRoute] = useState<Route>({ name: "home" });
  const [reload, setReload] = useState(0);

  useEffect(() => { if (cfg.data && !dirty) setForm(cfg.data.settings); }, [cfg.data, dirty]);

  const save = useMutation({
    mutationFn: () => api.put<ConfigResponse>("/api/storefront/admin/config", form as unknown as Record<string, unknown>),
    onSuccess: (d) => { qc.setQueryData(CONFIG_KEY, d); setDirty(false); setReload((n) => n + 1); toast("Draft saved.", "success"); },
    onError: (e) => toast(errorMessage(e), "error"),
  });

  const assetUrl = useMemo(() => new Map((cfg.data?.assets ?? []).map((a) => [a.id, a.url])), [cfg.data]);
  const override = useMemo<Partial<StoreSettings> | undefined>(() => {
    if (!form) return undefined;
    return {
      theme: form.theme, layout: form.layout, store_name: form.store_name || "Your store", tagline: form.tagline, description: form.description,
      primary_color: form.primary_color, accent_color: form.accent_color, phone: form.phone, email: form.email, address: form.address,
      opening_hours: form.opening_hours, delivery_enabled: form.delivery_enabled, pickup_enabled: form.pickup_enabled,
      whatsapp_enabled: form.whatsapp_enabled && !!form.whatsapp_number, offers_enabled: form.offers_enabled,
      delivery_fee: form.delivery_fee, free_delivery_above: form.free_delivery_above, min_order_amount: form.min_order_amount,
      delivery_note: form.delivery_note, pickup_note: form.pickup_note, show_availability: form.show_availability,
      logo_url: form.logo_asset_id ? assetUrl.get(form.logo_asset_id) ?? null : null,
      banner_autoplay: form.banner_autoplay, show_banner: form.show_banner, show_about: form.show_about,
      banner_urls: form.banner_asset_ids.map((i) => assetUrl.get(i)).filter((u): u is string => !!u),
    };
  }, [form, assetUrl]);

  if (cfg.isLoading || !cfg.data || !form) return <div className="text-muted py-4">Loading website settings…</div>;
  const c = cfg.data;
  const set = <K extends keyof Settings>(k: K, v: Settings[K]) => { setForm((cur) => (cur ? { ...cur, [k]: v } : cur)); setDirty(true); };
  const showPreview = tab === "design" || tab === "business" || tab === "selling";
  const width = DEVICES.find((d) => d.id === device)!.w;
  const badge = c.status === "published" ? "success" : c.status === "unpublished" ? "secondary" : "warning";

  return (
    <>
      <div className="d-flex flex-wrap align-items-center gap-2 mb-2">
        <h5 className="mb-0">Website</h5>
        <span className={`badge text-bg-${badge}`}>{c.status === "published" ? "Published" : c.status === "unpublished" ? "Unpublished" : "Draft"}</span>
        {c.has_unpublished_changes && c.status === "published" && <span className="badge text-bg-info">Unpublished changes</span>}
        {dirty && <span className="badge text-bg-danger">Not saved</span>}
        <div className="ms-auto d-flex gap-2">
          {canEdit && <button type="button" className="btn btn-primary btn-sm" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>{save.isPending ? "Saving…" : "Save draft"}</button>}
        </div>
      </div>
      <ul className="nav nav-tabs mb-3 flex-wrap">
        {TABS.filter((t) => t.id !== "orders" || can("website.orders_view")).map((t) => <li className="nav-item" key={t.id}><button type="button" className={`nav-link${tab === t.id ? " active" : ""}`} onClick={() => setTab(t.id)}>{t.label}</button></li>)}
      </ul>

      <div className="row g-3">
        <div className={showPreview ? "col-12 col-xl-5" : "col-12"}>
          {tab === "design" && <DesignTab c={c} f={form} set={set} canEdit={canEdit} />}
          {tab === "business" && <BusinessTab f={form} set={set} canEdit={canEdit} />}
          {tab === "selling" && <SellingTab f={form} set={set} canEdit={canEdit} />}
          {tab === "products" && <CatalogPane canEdit={canEdit} />}
          {tab === "categories" && <CategoriesTab canEdit={canEdit} />}
          {tab === "offers" && <OffersPane canEdit={canEdit} />}
          {tab === "orders" && <OrdersPane />}
          {tab === "publish" && <PublishTab c={c} dirty={dirty} canEdit={canEdit} />}
        </div>
        {showPreview && (
          <div className="col-12 col-xl-7">
            <div className="d-flex align-items-center gap-2 mb-2">
              <strong>Live preview</strong>
              <div className="btn-group btn-group-sm">{DEVICES.map((d) => <button key={d.id} type="button" className={`btn btn-outline-secondary${device === d.id ? " active" : ""}`} onClick={() => setDevice(d.id)}>{d.label}</button>)}</div>
              <button type="button" className="btn btn-sm btn-outline-secondary ms-auto" onClick={() => { setRoute({ name: "home" }); setReload((n) => n + 1); }}>Refresh</button>
            </div>
            <div className="border rounded bg-light p-2" style={{ overflowX: "auto" }}>
              <div style={{ width, maxWidth: "100%", margin: "0 auto", height: 640, overflowY: "auto", border: "1px solid #dee2e6", background: "#fff" }}>
                <StorefrontShell api={previewApi} route={route} onNavigate={setRoute} override={override} reloadKey={reload} />
              </div>
            </div>
            <div className="text-muted small mt-1">Preview shows your unsaved changes. Products and offers come from your real inventory. Ordering is disabled in preview.</div>
          </div>
        )}
      </div>
    </>
  );
}

type SetFn = <K extends keyof Settings>(k: K, v: Settings[K]) => void;
interface TabProps { f: Settings; set: SetFn; canEdit: boolean }

function Input({ label, value, onChange, disabled, type = "text", rows, hint, maxLength }: { label: string; value: string; onChange: (v: string) => void; disabled?: boolean; type?: string; rows?: number; hint?: string; maxLength?: number }) {
  return (
    <div className="mb-2">
      <label className="form-label mb-1">{label}</label>
      {rows ? <textarea className="form-control" rows={rows} value={value} maxLength={maxLength} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
        : <input className="form-control" type={type} value={value} maxLength={maxLength} disabled={disabled} onChange={(e) => onChange(e.target.value)} />}
      {hint && <div className="form-text">{hint}</div>}
    </div>
  );
}
function Switch({ label, checked, onChange, disabled, hint }: { label: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; hint?: string }) {
  return (
    <div className="form-check form-switch mb-2">
      <input className="form-check-input" type="checkbox" role="switch" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} id={`sw-${label}`} />
      <label className="form-check-label" htmlFor={`sw-${label}`}>{label}</label>
      {hint && <div className="form-text mt-0">{hint}</div>}
    </div>
  );
}

function readBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(new Error("Could not read the file."));
    r.readAsDataURL(file);
  });
}

function DesignTab({ c, f, set, canEdit }: TabProps & { c: ConfigResponse }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [busy, setBusy] = useState<"" | "logo" | "banner">("");
  const logoUrl = f.logo_asset_id ? c.assets.find((a) => a.id === f.logo_asset_id)?.url ?? null : null;
  async function upload(kind: "logo" | "banner", file: File | undefined) {
    if (!file) return;
    if (kind === "logo" && file.size > 600 * 1024) return toast("Logo must be under 600 KB.", "error");
    setBusy(kind);
    try {
      const data = kind === "banner" ? await shrinkImage(file, 1600, 0.85) : await readBase64(file);
      const r = await api.post<{ asset: { id: number } }>("/api/storefront/admin/assets", { kind, data_base64: data });
      // Put the new image into the form FIRST (this also marks the form "changed"). If the list were refreshed first, the parent's
      // "sync form from server" effect would run while the form is still "unchanged" and overwrite the new logo with the old value.
      if (kind === "logo") set("logo_asset_id", r.asset.id);
      else if (f.banner_asset_ids.length < 5) set("banner_asset_ids", [...f.banner_asset_ids, r.asset.id]);
      await qc.invalidateQueries({ queryKey: CONFIG_KEY });
      toast("Image uploaded. Click “Save draft” to keep it.", "success");
    } catch (e) { toast(errorMessage(e), "error"); } finally { setBusy(""); }
  }
  function pickTheme(id: string) {
    const t = c.themes[id];
    set("theme", id as Settings["theme"]);
    set("primary_color", t.primary);
    set("accent_color", t.accent);
  }
  return (
    <div className="card card-body">
      <label className="form-label">Theme</label>
      <div className="d-flex gap-2 flex-wrap mb-3">
        {Object.entries(c.themes).map(([id, t]) => (
          <button key={id} type="button" disabled={!canEdit} onClick={() => pickTheme(id)} className={`btn btn-outline-secondary${f.theme === id ? " active" : ""}`}>
            <span className="d-inline-block rounded-circle me-1" style={{ width: 12, height: 12, background: t.primary, verticalAlign: "middle" }} />{t.label}
          </button>))}
      </div>
      <label className="form-label">Homepage layout</label>
      <select className="form-select mb-3" value={f.layout} disabled={!canEdit} onChange={(e) => set("layout", e.target.value as Settings["layout"])}>
        {Object.entries(c.layouts).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </select>
      <div className="row g-2 mb-3">
        <div className="col-6"><label className="form-label">Primary colour</label><input type="color" className="form-control form-control-color w-100" value={f.primary_color} disabled={!canEdit} onChange={(e) => set("primary_color", e.target.value)} /></div>
        <div className="col-6"><label className="form-label">Accent colour</label><input type="color" className="form-control form-control-color w-100" value={f.accent_color} disabled={!canEdit} onChange={(e) => set("accent_color", e.target.value)} /></div>
      </div>
      <label className="form-label">Store logo <span className="text-muted small">(PNG, JPEG or WebP, max 600 KB)</span></label>
      <div className="d-flex align-items-center gap-3 mb-3">
        <div className="border rounded d-flex align-items-center justify-content-center bg-light" style={{ width: 64, height: 64, overflow: "hidden" }}>
          {logoUrl ? <img src={logoUrl} alt="logo" style={{ maxWidth: "100%", maxHeight: "100%" }} /> : <span className="text-muted small">No logo</span>}
        </div>
        {canEdit && <>
          <label className={`btn btn-outline-primary btn-sm mb-0${busy ? " disabled" : ""}`}>{busy === "logo" ? "Uploading…" : logoUrl ? "Change logo" : "Upload logo"}
            <input type="file" accept="image/png,image/jpeg,image/webp" hidden disabled={!!busy} onChange={(e) => { void upload("logo", e.target.files?.[0]); e.target.value = ""; }} /></label>
          {f.logo_asset_id && <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => set("logo_asset_id", null)}>Remove</button>}
        </>}
      </div>

      <hr />
      <div className="form-check form-switch mb-2">
        <input className="form-check-input" type="checkbox" role="switch" id="sw-banner" checked={f.show_banner} disabled={!canEdit} onChange={(e) => set("show_banner", e.target.checked)} />
        <label className="form-check-label fw-semibold" htmlFor="sw-banner">Show banner on the home page</label>
        <div className="form-text mt-0">{f.show_banner ? "Your banner images (or a coloured header if you add none) appear at the top." : "Banner is OFF — customers see the products straight away."}</div>
      </div>
      {f.show_banner && <>
        <label className="form-label mb-1">Banner images <span className="text-muted small">(optional, up to 5, wide pictures like 1600×500)</span></label>
        <div className="d-flex gap-2 flex-wrap mb-2">
          {f.banner_asset_ids.map((id) => (
            <div key={id} className="position-relative">
              {c.assets.find((a) => a.id === id) ? <img src={c.assets.find((a) => a.id === id)!.url} alt="banner" style={{ height: 64, borderRadius: 8, border: "1px solid #dee2e6" }} /> : <div className="border rounded text-muted small p-3">image</div>}
              {canEdit && <button type="button" className="btn btn-sm btn-danger position-absolute top-0 end-0 py-0 px-1" onClick={() => set("banner_asset_ids", f.banner_asset_ids.filter((x) => x !== id))}>×</button>}
            </div>))}
        </div>
        {canEdit && f.banner_asset_ids.length < 5 && (
          <label className={`btn btn-outline-primary btn-sm mb-2${busy ? " disabled" : ""}`}>{busy === "banner" ? "Uploading…" : "+ Add banner image"}
            <input type="file" accept="image/png,image/jpeg,image/webp" hidden disabled={!!busy} onChange={(e) => { void upload("banner", e.target.files?.[0]); e.target.value = ""; }} /></label>
        )}
        {f.banner_asset_ids.length > 1 && <div className="form-check form-switch mb-1"><input className="form-check-input" type="checkbox" role="switch" id="sw-autoplay" checked={f.banner_autoplay} disabled={!canEdit} onChange={(e) => set("banner_autoplay", e.target.checked)} /><label className="form-check-label" htmlFor="sw-autoplay">Slide automatically (moving banners)</label></div>}
        {!f.banner_asset_ids.length && <div className="form-text">No banner image? Your store name, tagline and a "Shop now" button show in a coloured header instead.</div>}
      </>}
    </div>
  );
}

function BusinessTab({ f, set, canEdit }: TabProps) {
  return (
    <div className="card card-body">
      <Input label="Store name" value={f.store_name} maxLength={120} disabled={!canEdit} onChange={(v) => set("store_name", v)} />
      <Input label="Tagline" value={f.tagline} maxLength={160} disabled={!canEdit} onChange={(v) => set("tagline", v)} />
      <Input label="About the store" rows={4} value={f.description} maxLength={2000} disabled={!canEdit} onChange={(v) => set("description", v)} hint="Shown in an “About us” section at the bottom of the home page, together with address, phone and opening hours." />
      <Switch label="Show the “About us” section" checked={f.show_about} disabled={!canEdit} onChange={(v) => set("show_about", v)} />
      <Input label="Phone" value={f.phone} maxLength={20} disabled={!canEdit} onChange={(v) => set("phone", v)} />
      <Input label="WhatsApp number" value={f.whatsapp_number} disabled={!canEdit} onChange={(v) => set("whatsapp_number", v)} hint="Your store's own number. 10 digits, or with country code. Customers' WhatsApp opens with a message to this number." />
      <Input label="Email" value={f.email} maxLength={120} disabled={!canEdit} onChange={(v) => set("email", v)} />
      <Input label="Address" rows={2} value={f.address} maxLength={500} disabled={!canEdit} onChange={(v) => set("address", v)} />
      <Input label="Opening hours" rows={3} value={f.opening_hours} maxLength={600} disabled={!canEdit} onChange={(v) => set("opening_hours", v)} hint="One line per day, e.g. Mon–Sat: 9 am – 10 pm" />
    </div>
  );
}

function SellingTab({ f, set, canEdit }: TabProps) {
  return (
    <div className="card card-body">
      <Switch label="Home delivery" checked={f.delivery_enabled} disabled={!canEdit} onChange={(v) => set("delivery_enabled", v)} />
      <Switch label="Store pickup" checked={f.pickup_enabled} disabled={!canEdit} onChange={(v) => set("pickup_enabled", v)} />
      <Switch label="WhatsApp ordering / enquiry" checked={f.whatsapp_enabled} disabled={!canEdit} onChange={(v) => set("whatsapp_enabled", v)} />
      <Switch label="Show offers" checked={f.offers_enabled} disabled={!canEdit} onChange={(v) => set("offers_enabled", v)} />
      <Switch label="Show stock status (In stock / Low stock)" checked={f.show_availability} disabled={!canEdit} onChange={(v) => set("show_availability", v)} />
      <Switch label="Allow online orders for prescription (Rx) medicines" checked={f.allow_rx_orders} disabled={!canEdit} onChange={(v) => set("allow_rx_orders", v)}
        hint="Off = Rx medicines are shown for enquiry only. On = customers must confirm they will show a prescription, and you must check it before billing. You are responsible for following pharmacy law." />
      <div className="alert alert-secondary py-2 small">No online payment: customers pay you on delivery / pickup.</div>
      <div className="row g-2">
        <div className="col-4"><Input label="Delivery fee (₹)" type="number" value={f.delivery_fee} disabled={!canEdit} onChange={(v) => set("delivery_fee", v)} /></div>
        <div className="col-4"><Input label="Free delivery above (₹)" type="number" value={f.free_delivery_above ?? ""} disabled={!canEdit} onChange={(v) => set("free_delivery_above", v === "" ? null : v)} /></div>
        <div className="col-4"><Input label="Minimum order (₹)" type="number" value={f.min_order_amount} disabled={!canEdit} onChange={(v) => set("min_order_amount", v)} /></div>
      </div>
      <Input label="Delivery note" value={f.delivery_note} maxLength={300} disabled={!canEdit} onChange={(v) => set("delivery_note", v)} hint="e.g. We deliver within 5 km, 2–4 pm and 6–8 pm." />
      <Input label="Pickup note" value={f.pickup_note} maxLength={300} disabled={!canEdit} onChange={(v) => set("pickup_note", v)} />
      <hr />
      <Input label="SEO title" value={f.meta_title} maxLength={70} disabled={!canEdit} onChange={(v) => set("meta_title", v)} />
      <Input label="SEO description" rows={2} value={f.meta_description} maxLength={170} disabled={!canEdit} onChange={(v) => set("meta_description", v)} />
    </div>
  );
}

function PublishTab({ c, dirty, canEdit }: { c: ConfigResponse; dirty: boolean; canEdit: boolean }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [slug, setSlug] = useState(c.slug);
  const [host, setHost] = useState("");
  const done = (d: ConfigResponse, msg: string) => { qc.setQueryData(CONFIG_KEY, d); toast(msg, "success"); };
  const fail = (e: unknown) => toast(errorMessage(e), "error");
  const publish = useMutation({ mutationFn: () => api.post<ConfigResponse>("/api/storefront/admin/publish"), onSuccess: (d) => done(d, "Website published."), onError: fail });
  const unpublish = useMutation({ mutationFn: () => api.post<ConfigResponse>("/api/storefront/admin/unpublish"), onSuccess: (d) => done(d, "Website unpublished."), onError: fail });
  const saveSlug = useMutation({ mutationFn: () => api.put<ConfigResponse>("/api/storefront/admin/subdomain", { slug }), onSuccess: (d) => done(d, "Address saved."), onError: fail });
  const addDomain = useMutation({ mutationFn: () => api.post<ConfigResponse>("/api/storefront/admin/custom-domain", { hostname: host }), onSuccess: (d) => { setHost(""); done(d, "Domain requested."); }, onError: fail });
  const rmDomain = useMutation({ mutationFn: (id: number) => api.delete<ConfigResponse>(`/api/storefront/admin/custom-domain/${id}`), onSuccess: (d) => done(d, "Domain removed."), onError: fail });
  const sub = c.domains.find((d) => d.kind === "subdomain");
  return (
    <div className="row g-3">
      <div className="col-12 col-lg-6"><div className="card card-body">
        <h6>Publishing</h6>
        <p className="small text-muted mb-2">Status: <strong>{c.status}</strong>{c.published_at ? ` · last published ${new Date(c.published_at).toLocaleString()}` : ""}.
          Publishing copies your saved draft to the public site. {dirty && <span className="text-danger">You have unsaved changes — save the draft first.</span>}</p>
        {sub?.url && <p className="small mb-2">Public address: <a href={sub.url} target="_blank" rel="noopener noreferrer">{sub.url}</a></p>}
        {canEdit && <div className="d-flex gap-2">
          <button type="button" className="btn btn-success" disabled={dirty || publish.isPending} onClick={() => publish.mutate()}>{c.status === "published" ? "Publish changes" : "Publish website"}</button>
          {c.status === "published" && <button type="button" className="btn btn-outline-danger" disabled={unpublish.isPending} onClick={() => { if (window.confirm("Take the website offline? Customers will see 'Store not found'.")) unpublish.mutate(); }}>Unpublish</button>}
        </div>}
      </div></div>
      <div className="col-12 col-lg-6"><div className="card card-body">
        <h6>Web address</h6>
        {c.base_domain ? (
          <div className="input-group mb-2">
            <input className="form-control" value={slug} disabled={!canEdit} onChange={(e) => setSlug(e.target.value.toLowerCase())} />
            <span className="input-group-text">.{c.base_domain}</span>
            {canEdit && <button type="button" className="btn btn-outline-primary" disabled={saveSlug.isPending || slug === c.slug} onClick={() => saveSlug.mutate()}>Save</button>}
          </div>
        ) : <div className="alert alert-warning py-2 small">Store addresses are not configured on this server (STOREFRONT_BASE_DOMAIN).</div>}
        <h6 className="mt-3">Custom domain (optional)</h6>
        {c.domains.filter((d) => d.kind === "custom").map((d) => (
          <div key={d.id} className="small mb-2"><strong>{d.hostname}</strong> <span className={`badge text-bg-${d.status === "active" ? "success" : "warning"}`}>{d.status}</span>
            {d.dns_help && <div className="text-muted">{d.dns_help}</div>}
            {canEdit && <button type="button" className="btn btn-link btn-sm text-danger p-0 ms-2" onClick={() => rmDomain.mutate(d.id)}>remove</button>}</div>))}
        {canEdit && <div className="input-group"><input className="form-control" placeholder="www.mystore.com" value={host} onChange={(e) => setHost(e.target.value)} />
          <button type="button" className="btn btn-outline-secondary" disabled={!host.trim() || addDomain.isPending} onClick={() => addDomain.mutate()}>Request</button></div>}
        <div className="form-text">A custom domain stays inactive until the platform team verifies you own it.</div>
      </div></div>
    </div>
  );
}
