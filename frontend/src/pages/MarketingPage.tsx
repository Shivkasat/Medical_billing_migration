import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { useBranch } from "../branch/BranchContext";
import { api } from "../lib/api";
import BusinessCardSvg from "../marketing/CardTemplates";
import {
  downloadBlob,
  downloadSvg,
  downloadVCard,
  fileToDataUrl,
  formatShareText,
  safeSlug,
  shareCardImage,
  shareOnWhatsApp,
  svgElementToPngBlob,
  urlToDataUrl,
} from "../marketing/cardExport";
import "../marketing/marketing.css";
import {
  CARD_TEMPLATES,
  type CardProfile,
  type CardTemplateId,
  DEFAULT_CARD_PROFILE,
  type QrMode,
  SERVICE_PRESETS,
  TAGLINE_PRESETS,
} from "../marketing/types";
import { useToast } from "../ui/Toast";

interface ShopSettingsRes {
  settings: { name: string; address: string; phone: string };
}

interface StorefrontConfigRes {
  slug: string;
  status: string;
  settings: {
    store_name: string;
    tagline: string;
    logo_asset_id: number | null;
    phone: string;
    whatsapp_number: string;
    email: string;
    address: string;
    opening_hours: string;
  };
  domains: { kind: string; status: string; hostname: string; url: string | null }[];
  assets: { id: number; url: string }[];
}

type EditorTab = "brand" | "contact" | "compliance";
type PreviewSide = "front" | "back" | "both";
type PrintLayout = "single-front" | "single-both" | "sheet-front" | "sheet-both";

const STORAGE_KEY = "pharmacy_marketing_card_v1";

interface SavedState {
  templateId: CardTemplateId;
  profile: CardProfile;
}

function loadSavedState(): SavedState | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SavedState>;
    if (!parsed || !parsed.profile) return null;
    const validTemplate = CARD_TEMPLATES.some((t) => t.id === parsed.templateId)
      ? (parsed.templateId as CardTemplateId)
      : "royal-gold";
    return {
      templateId: validTemplate,
      profile: { ...DEFAULT_CARD_PROFILE, ...parsed.profile },
    };
  } catch {
    return null;
  }
}

export default function MarketingPage() {
  const { user, can } = useAuth();
  const { active: activeBranch } = useBranch();
  const toast = useToast();

  const saved = useMemo(() => loadSavedState(), []);
  const [templateId, setTemplateId] = useState<CardTemplateId>(saved?.templateId ?? "royal-gold");
  const [profile, setProfile] = useState<CardProfile>(saved?.profile ?? DEFAULT_CARD_PROFILE);
  const [editorTab, setEditorTab] = useState<EditorTab>("brand");
  const [previewSide, setPreviewSide] = useState<PreviewSide>("front");
  const [gallerySide, setGallerySide] = useState<"front" | "back">("front");
  const [categoryFilter, setCategoryFilter] = useState<string>("All");
  const [showGuide, setShowGuide] = useState(false);
  const [customService, setCustomService] = useState("");
  const [busy, setBusy] = useState<string>("");
  const [printLayout, setPrintLayout] = useState<PrintLayout>("sheet-front");
  const [printMenuOpen, setPrintMenuOpen] = useState(false);

  const frontSvgRef = useRef<SVGSVGElement>(null);
  const backSvgRef = useRef<SVGSVGElement>(null);
  const hydratedRef = useRef(false);

  const shopSettingsQ = useQuery({
    queryKey: ["shop", "settings"],
    queryFn: () => api.get<ShopSettingsRes>("/api/settings"),
  });

  const storefrontQ = useQuery({
    queryKey: ["website", "config"],
    queryFn: () => __MEDVERSE_DESKTOP__ ? Promise.resolve(null) : api.get<StorefrontConfigRes>("/api/storefront/admin/config"),
    enabled: !__MEDVERSE_DESKTOP__ && can("website.view"),
    retry: false,
  });

  // Persist user edits locally
  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ templateId, profile }));
    } catch {
      // Ignore quota exceeded (e.g., huge logo)
    }
  }, [templateId, profile]);

  function deriveStoreUrl(cfg: StorefrontConfigRes | null | undefined): string {
    if (!cfg) return "";
    const activeCustom = cfg.domains.find((d) => d.kind === "custom" && d.status === "active");
    if (activeCustom?.url) return activeCustom.url;
    const sub = cfg.domains.find((d) => d.kind === "subdomain");
    return sub?.url || "";
  }

  async function syncFromShop(overwrite: boolean) {
    const s = shopSettingsQ.data?.settings;
    const wf = storefrontQ.data?.settings;
    const storeUrl = deriveStoreUrl(storefrontQ.data);

    let logoUrlToLoad: string | null = null;
    if (wf?.logo_asset_id && storefrontQ.data?.assets) {
      logoUrlToLoad = storefrontQ.data.assets.find((a) => a.id === wf.logo_asset_id)?.url ?? null;
    }
    const fetchedLogo = logoUrlToLoad && (overwrite || !profile.logoDataUrl) ? await urlToDataUrl(logoUrlToLoad) : null;

    setProfile((cur) => {
      const pick = (existing: string, incoming: string | undefined | null, fallback = "") => {
        if (overwrite) return (incoming || "").trim() || existing || fallback;
        return existing.trim() ? existing : (incoming || "").trim() || fallback;
      };
      const shopNameVal = pick(
        cur.shopName === DEFAULT_CARD_PROFILE.shopName ? "" : cur.shopName,
        wf?.store_name || s?.name,
        DEFAULT_CARD_PROFILE.shopName,
      );
      return {
        ...cur,
        shopName: shopNameVal,
        tagline: pick(cur.tagline, wf?.tagline, DEFAULT_CARD_PROFILE.tagline),
        ownerName: pick(cur.ownerName, user?.name),
        phone: pick(cur.phone, activeBranch?.phone || wf?.phone || s?.phone),
        whatsapp: pick(cur.whatsapp, wf?.whatsapp_number || activeBranch?.phone || s?.phone),
        email: pick(cur.email, wf?.email),
        website: pick(cur.website, storeUrl),
        address: pick(cur.address, activeBranch?.address || wf?.address || s?.address),
        timings: pick(cur.timings, wf?.opening_hours?.split("\n")[0], DEFAULT_CARD_PROFILE.timings),
        logoDataUrl: fetchedLogo ?? cur.logoDataUrl,
      };
    });
    if (overwrite) toast("Synced details from Shop & Website settings.", "success");
  }

  // First-time automatic hydration when no saved card exists yet
  useEffect(() => {
    if (hydratedRef.current || saved) return;
    if (!shopSettingsQ.isSuccess && !storefrontQ.isSuccess) return;
    hydratedRef.current = true;
    void syncFromShop(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shopSettingsQ.isSuccess, storefrontQ.isSuccess]);

  const setField = <K extends keyof CardProfile>(key: K, val: CardProfile[K]) => {
    setProfile((cur) => ({ ...cur, [key]: val }));
  };

  function toggleService(label: string) {
    setProfile((cur) => {
      const exists = cur.services.includes(label);
      if (exists) return { ...cur, services: cur.services.filter((s) => s !== label) };
      if (cur.services.length >= 6) {
        toast("You can highlight up to 6 services on the back of the card.", "warning");
        return cur;
      }
      return { ...cur, services: [...cur.services, label] };
    });
  }

  function addCustomService() {
    const clean = customService.trim();
    if (!clean) return;
    if (profile.services.includes(clean)) {
      setCustomService("");
      return;
    }
    if (profile.services.length >= 6) {
      toast("Maximum 6 services fit cleanly on the card back. Remove one first.", "warning");
      return;
    }
    setProfile((cur) => ({ ...cur, services: [...cur.services, clean] }));
    setCustomService("");
  }

  async function onPickLogo(file: File | undefined) {
    if (!file) return;
    try {
      const dataUrl = await fileToDataUrl(file);
      setField("logoDataUrl", dataUrl);
      toast("Logo added to your business cards.", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not load logo.", "error");
    }
  }

  async function onUseWebsiteLogo() {
    const wf = storefrontQ.data?.settings;
    const url = wf?.logo_asset_id ? storefrontQ.data?.assets.find((a) => a.id === wf.logo_asset_id)?.url : null;
    if (!url) {
      toast("No logo uploaded in Website Builder yet.", "warning");
      return;
    }
    const dataUrl = await urlToDataUrl(url);
    if (!dataUrl) {
      toast("Could not load website logo.", "error");
      return;
    }
    setField("logoDataUrl", dataUrl);
    toast("Website logo applied.", "success");
  }

  function activeSvgEl(side: "front" | "back"): SVGSVGElement | null {
    return side === "back" ? backSvgRef.current : frontSvgRef.current;
  }

  async function handleDownloadPng(side: "front" | "back") {
    const el = activeSvgEl(side);
    if (!el) return;
    setBusy(`png-${side}`);
    try {
      const blob = await svgElementToPngBlob(el, 2100, 1200);
      downloadBlob(blob, `${safeSlug(profile.shopName)}-${templateId}-${side}-HD.png`);
      toast(`Downloaded 2100×1200 HD ${side.toUpperCase()} PNG!`, "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "PNG export failed.", "error");
    } finally {
      setBusy("");
    }
  }

  async function handleShareImage() {
    const side: "front" | "back" = previewSide === "back" ? "back" : "front";
    const el = activeSvgEl(side);
    if (!el) return;
    setBusy("share");
    try {
      const result = await shareCardImage(el, profile, side);
      if (result === "shared") toast("Card shared!", "success");
      else toast("HD PNG saved! You can attach it directly on WhatsApp or Instagram.", "success");
    } catch (err) {
      if (!(err instanceof DOMException && err.name === "AbortError")) {
        toast(err instanceof Error ? err.message : "Share failed.", "error");
      }
    } finally {
      setBusy("");
    }
  }

  function handleDownloadSvg(side: "front" | "back") {
    const el = activeSvgEl(side);
    if (!el) return;
    downloadSvg(el, `${safeSlug(profile.shopName)}-${templateId}-${side}.svg`);
    toast(`Vector SVG (${side}) downloaded for print shop.`, "success");
  }

  async function handleCopyText() {
    try {
      await navigator.clipboard.writeText(formatShareText(profile));
      toast("Digital card text copied!", "success");
    } catch {
      toast("Could not access clipboard.", "error");
    }
  }

  function triggerPrint(layout: PrintLayout) {
    setPrintLayout(layout);
    setPrintMenuOpen(false);
    window.setTimeout(() => window.print(), 80);
  }

  const activeTemplate = CARD_TEMPLATES.find((t) => t.id === templateId) ?? CARD_TEMPLATES[0];
  const filteredTemplates = useMemo(
    () => (categoryFilter === "All" ? CARD_TEMPLATES : CARD_TEMPLATES.filter((t) => t.category === categoryFilter)),
    [categoryFilter],
  );

  // Readiness checklist
  const essentials = [
    { label: "Pharmacy Name", ok: !!profile.shopName.trim() },
    { label: "Owner / Pharmacist", ok: !!profile.ownerName.trim() },
    { label: "Phone Number", ok: !!profile.phone.trim() },
    { label: "WhatsApp Order No.", ok: !!profile.whatsapp.trim() },
    { label: "Store Address", ok: !!profile.address.trim() },
    { label: "Store Timings", ok: !!profile.timings.trim() },
    { label: "Drug License (D.L.)", ok: !!profile.dlNumber.trim() },
    { label: "Logo or Website", ok: !!(profile.logoDataUrl || profile.website.trim()) },
  ];
  const readyCount = essentials.filter((e) => e.ok).length;

  return (
    <div className="pb-4">
      {/* Main Interactive Studio (hidden during print) */}
      <div className="no-print">
        {/* Top Header */}
        <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
          <div>
            <div className="d-flex align-items-center gap-2">
              <h4 className="mb-0 fw-bold">Marketing Studio</h4>
              <span className="badge rounded-pill text-bg-primary">10 Pro Business Cards</span>
              <span className={`badge rounded-pill ${readyCount >= 6 ? "text-bg-success" : "text-bg-warning"}`}>
                Card Readiness: {readyCount}/{essentials.length}
              </span>
            </div>
            <div className="text-muted small mt-1">
              Design, share on WhatsApp, export 300+ DPI HD images, or print standard 89×51mm A4 sheets for your pharmacy.
            </div>
          </div>

          <div className="d-flex flex-wrap gap-2">
            <button
              type="button"
              className="btn btn-sm btn-outline-primary"
              onClick={() => setShowGuide((v) => !v)}
            >
              {showGuide ? "Hide Card Guide" : "What Goes on a Pharmacy Card?"}
            </button>
            <button
              type="button"
              className="btn btn-sm btn-outline-secondary"
              onClick={() => void syncFromShop(true)}
            >
              Sync from Shop Settings
            </button>
          </div>
        </div>

        {/* Pharmacy Card Essentials Guide (Collapsible) */}
        {showGuide && (
          <div className="card card-s mb-3 border-start border-4 border-primary">
            <div className="card-body py-3">
              <div className="d-flex flex-wrap justify-content-between align-items-center mb-2">
                <h6 className="mb-0 fw-bold text-primary">World-Class Pharmacy Business Card Checklist</h6>
                <span className="small text-muted">Missing items can be filled in the editor below</span>
              </div>
              <div className="row g-2 small">
                <div className="col-12 col-md-6 col-xl-3">
                  <div className="p-2 rounded bg-light h-100">
                    <div className="fw-bold mb-1">1. Brand & Authority</div>
                    <div className="text-muted">Store name, custom logo/Rx crest, tagline, plus Owner & Pharmacist qualification (e.g. <em>B.Pharm</em>) builds immediate patient & doctor trust.</div>
                  </div>
                </div>
                <div className="col-12 col-md-6 col-xl-3">
                  <div className="p-2 rounded bg-light h-100">
                    <div className="fw-bold mb-1">2. Instant Ordering Channels</div>
                    <div className="text-muted">Phone + dedicated <strong>WhatsApp Rx number</strong> + smart QR code so customers scan once to send prescription photos or browse your online store.</div>
                  </div>
                </div>
                <div className="col-12 col-md-6 col-xl-3">
                  <div className="p-2 rounded bg-light h-100">
                    <div className="fw-bold mb-1">3. Legal Compliance (Trust)</div>
                    <div className="text-muted"><strong>Drug License No. (20B/21B)</strong> & optional GSTIN reassure doctors, clinics, and B2B stockists that your pharmacy is 100% licensed.</div>
                  </div>
                </div>
                <div className="col-12 col-md-6 col-xl-3">
                  <div className="p-2 rounded bg-light h-100">
                    <div className="fw-bold mb-1">4. Back-of-Card Conversion</div>
                    <div className="text-muted">Clear store timings + 6 service badges (<em>Free Home Delivery, Chronic Refills, 24×7</em>) + large scannable QR turn every card into repeat orders.</div>
                  </div>
                </div>
              </div>
              <div className="d-flex flex-wrap gap-2 mt-2 pt-2 border-top">
                {essentials.map((e) => (
                  <span key={e.label} className={`badge ${e.ok ? "text-bg-success" : "text-bg-light text-dark border"}`}>
                    {e.ok ? "✓" : "○"} {e.label}
                  </span>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* Studio: Left Editor + Right Live Preview */}
        <div className="row g-3 mb-4">
          {/* Left Editor Panel */}
          <div className="col-12 col-lg-5 col-xl-4">
            <div className="card card-s h-100">
              <div className="card-header bg-white border-bottom pt-2 pb-0">
                <ul className="nav nav-tabs card-header-tabs">
                  <li className="nav-item">
                    <button
                      type="button"
                      className={`nav-link py-2 px-3${editorTab === "brand" ? " active" : ""}`}
                      onClick={() => setEditorTab("brand")}
                    >
                      1. Brand
                    </button>
                  </li>
                  <li className="nav-item">
                    <button
                      type="button"
                      className={`nav-link py-2 px-3${editorTab === "contact" ? " active" : ""}`}
                      onClick={() => setEditorTab("contact")}
                    >
                      2. Contact & QR
                    </button>
                  </li>
                  <li className="nav-item">
                    <button
                      type="button"
                      className={`nav-link py-2 px-3${editorTab === "compliance" ? " active" : ""}`}
                      onClick={() => setEditorTab("compliance")}
                    >
                      3. License & Services
                    </button>
                  </li>
                </ul>
              </div>

              <div className="card-body">
                {editorTab === "brand" && (
                  <>
                    <div className="mb-2">
                      <label className="form-label small fw-semibold mb-1">Pharmacy / Medical Store Name</label>
                      <input
                        className="form-control form-control-sm"
                        maxLength={60}
                        value={profile.shopName}
                        onChange={(e) => setField("shopName", e.target.value)}
                        placeholder="e.g. Apex Health Pharmacy"
                      />
                    </div>
                    <div className="mb-2">
                      <label className="form-label small fw-semibold mb-1">Tagline / Slogan</label>
                      <input
                        className="form-control form-control-sm"
                        maxLength={90}
                        value={profile.tagline}
                        onChange={(e) => setField("tagline", e.target.value)}
                        placeholder="Trusted Care · Genuine Medicines"
                      />
                      <div className="d-flex flex-wrap gap-1 mt-1">
                        {TAGLINE_PRESETS.map((t) => (
                          <button
                            key={t}
                            type="button"
                            className="btn btn-outline-secondary py-0 px-2"
                            style={{ fontSize: "0.7rem" }}
                            onClick={() => setField("tagline", t)}
                          >
                            {t.split("·")[0].trim()}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div className="row g-2 mb-2">
                      <div className="col-12 col-sm-6">
                        <label className="form-label small fw-semibold mb-1">Owner / Pharmacist Name</label>
                        <input
                          className="form-control form-control-sm"
                          maxLength={45}
                          value={profile.ownerName}
                          onChange={(e) => setField("ownerName", e.target.value)}
                          placeholder="e.g. Dr. Rajesh Sharma"
                        />
                      </div>
                      <div className="col-12 col-sm-6">
                        <label className="form-label small fw-semibold mb-1">Designation / Degree</label>
                        <input
                          className="form-control form-control-sm"
                          maxLength={45}
                          value={profile.designation}
                          onChange={(e) => setField("designation", e.target.value)}
                          placeholder="Proprietor & Reg. Pharmacist"
                        />
                      </div>
                    </div>

                    <hr className="my-2" />
                    <label className="form-label small fw-semibold mb-1">Pharmacy Logo (Optional)</label>
                    <div className="d-flex align-items-center gap-2 flex-wrap mb-3">
                      {profile.logoDataUrl ? (
                        <img
                          src={profile.logoDataUrl}
                          alt="Store logo"
                          className="border rounded bg-white"
                          style={{ width: 42, height: 42, objectFit: "contain" }}
                        />
                      ) : (
                        <div
                          className="border rounded bg-light d-flex align-items-center justify-content-center text-muted"
                          style={{ width: 42, height: 42, fontSize: "0.7rem" }}
                        >
                          Emblem
                        </div>
                      )}
                      <label className="btn btn-sm btn-outline-primary mb-0">
                        Upload Logo
                        <input
                          type="file"
                          accept="image/png,image/jpeg,image/webp,image/svg+xml"
                          hidden
                          onChange={(e) => {
                            void onPickLogo(e.target.files?.[0]);
                            e.target.value = "";
                          }}
                        />
                      </label>
                      {can("website.view") && (
                        <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => void onUseWebsiteLogo()}>
                          Use Website Logo
                        </button>
                      )}
                      {profile.logoDataUrl && (
                        <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => setField("logoDataUrl", null)}>
                          Remove
                        </button>
                      )}
                    </div>

                    <label className="form-label small fw-semibold mb-1">Accent Color Customization</label>
                    <div className="d-flex align-items-center gap-2 flex-wrap">
                      <button
                        type="button"
                        className={`mkt-swatch${profile.accentOverride === "" ? " active" : ""}`}
                        style={{ background: activeTemplate.swatchAccent }}
                        title="Template Default"
                        onClick={() => setField("accentOverride", "")}
                      />
                      {["#D4AF37", "#10B981", "#2563EB", "#0D9488", "#E11D48", "#7C3AED", "#EA580C"].map((hex) => (
                        <button
                          key={hex}
                          type="button"
                          className={`mkt-swatch${profile.accentOverride === hex ? " active" : ""}`}
                          style={{ background: hex }}
                          title={hex}
                          onClick={() => setField("accentOverride", hex)}
                        />
                      ))}
                      <input
                        type="color"
                        className="form-control form-control-color form-control-sm"
                        style={{ width: 32, height: 26, padding: 2 }}
                        value={profile.accentOverride || activeTemplate.swatchAccent}
                        onChange={(e) => setField("accentOverride", e.target.value)}
                        title="Pick custom accent color"
                      />
                      {profile.accentOverride && (
                        <button type="button" className="btn btn-link btn-sm p-0 text-decoration-none" onClick={() => setField("accentOverride", "")}>
                          Reset
                        </button>
                      )}
                    </div>
                  </>
                )}

                {editorTab === "contact" && (
                  <>
                    <div className="row g-2 mb-2">
                      <div className="col-12 col-sm-6">
                        <label className="form-label small fw-semibold mb-1">Phone Number</label>
                        <input
                          className="form-control form-control-sm"
                          maxLength={24}
                          value={profile.phone}
                          onChange={(e) => setField("phone", e.target.value)}
                          placeholder="+91 98765 43210"
                        />
                      </div>
                      <div className="col-12 col-sm-6">
                        <label className="form-label small fw-semibold mb-1">WhatsApp Order No.</label>
                        <input
                          className="form-control form-control-sm"
                          maxLength={24}
                          value={profile.whatsapp}
                          onChange={(e) => setField("whatsapp", e.target.value)}
                          placeholder="+91 98765 43210"
                        />
                      </div>
                    </div>
                    <div className="row g-2 mb-2">
                      <div className="col-12 col-sm-6">
                        <label className="form-label small fw-semibold mb-1">Email</label>
                        <input
                          className="form-control form-control-sm"
                          maxLength={80}
                          value={profile.email}
                          onChange={(e) => setField("email", e.target.value)}
                          placeholder="care@apexpharmacy.in"
                        />
                      </div>
                      <div className="col-12 col-sm-6">
                        <label className="form-label small fw-semibold mb-1">Website / Online Store</label>
                        <input
                          className="form-control form-control-sm"
                          maxLength={100}
                          value={profile.website}
                          onChange={(e) => setField("website", e.target.value)}
                          placeholder="shop.yourpharmacy.in"
                        />
                      </div>
                    </div>
                    <div className="mb-2">
                      <label className="form-label small fw-semibold mb-1">Store Address & Landmark</label>
                      <textarea
                        className="form-control form-control-sm"
                        rows={2}
                        maxLength={140}
                        value={profile.address}
                        onChange={(e) => setField("address", e.target.value)}
                        placeholder="Shop 4, Ground Floor, Near City Hospital, MG Road"
                      />
                    </div>
                    <div className="mb-3">
                      <label className="form-label small fw-semibold mb-1">Store Timings</label>
                      <input
                        className="form-control form-control-sm"
                        maxLength={60}
                        value={profile.timings}
                        onChange={(e) => setField("timings", e.target.value)}
                        placeholder="Mon–Sun: 8:00 AM – 10:30 PM"
                      />
                    </div>

                    <hr className="my-2" />
                    <div className="mb-2">
                      <label className="form-label small fw-semibold mb-1">Smart QR Code Action</label>
                      <select
                        className="form-select form-select-sm"
                        value={profile.qrMode}
                        onChange={(e) => setField("qrMode", e.target.value as QrMode)}
                      >
                        <option value="whatsapp">WhatsApp Rx Order (Scan to message pharmacy)</option>
                        <option value="website">Online Storefront (Scan to open website)</option>
                        <option value="vcard">Save Phone Contact (1-Tap vCard)</option>
                        <option value="custom">Custom Link (Google Maps / UPI / Linktree)</option>
                      </select>
                    </div>
                    {profile.qrMode === "custom" && (
                      <div className="mb-2">
                        <label className="form-label small fw-semibold mb-1">Custom QR Link</label>
                        <input
                          className="form-control form-control-sm"
                          value={profile.customQrUrl}
                          onChange={(e) => setField("customQrUrl", e.target.value)}
                          placeholder="https://maps.google.com/..."
                        />
                      </div>
                    )}
                    <div className="form-check form-switch">
                      <input
                        className="form-check-input"
                        type="checkbox"
                        id="mktShowQrFront"
                        checked={profile.showQrOnFront}
                        onChange={(e) => setField("showQrOnFront", e.target.checked)}
                      />
                      <label className="form-check-label small fw-semibold" htmlFor="mktShowQrFront">
                        Show QR Code on Front Side (always shown on Back)
                      </label>
                    </div>
                  </>
                )}

                {editorTab === "compliance" && (
                  <>
                    <div className="mb-2">
                      <label className="form-label small fw-semibold mb-1">Drug License No. (D.L. 20B / 21B)</label>
                      <input
                        className="form-control form-control-sm"
                        maxLength={50}
                        value={profile.dlNumber}
                        onChange={(e) => setField("dlNumber", e.target.value)}
                        placeholder="e.g. MH-MZ4-20B/145890"
                      />
                    </div>
                    <div className="mb-2">
                      <label className="form-label small fw-semibold mb-1">GSTIN (Optional)</label>
                      <input
                        className="form-control form-control-sm"
                        maxLength={24}
                        value={profile.gstin}
                        onChange={(e) => setField("gstin", e.target.value.toUpperCase())}
                        placeholder="e.g. 27AABCU9603R1ZM"
                      />
                    </div>
                    <div className="form-check form-switch mb-3">
                      <input
                        className="form-check-input"
                        type="checkbox"
                        id="mktShowComp"
                        checked={profile.showCompliance}
                        onChange={(e) => setField("showCompliance", e.target.checked)}
                      />
                      <label className="form-check-label small fw-semibold" htmlFor="mktShowComp">
                        Print Drug License & GSTIN on Card
                      </label>
                    </div>

                    <hr className="my-2" />
                    <label className="form-label small fw-semibold mb-1">
                      Back-of-Card Service Highlights ({profile.services.length}/6)
                    </label>
                    <div className="d-flex flex-wrap gap-1 mb-2">
                      {SERVICE_PRESETS.map((srv) => {
                        const on = profile.services.includes(srv);
                        return (
                          <button
                            key={srv}
                            type="button"
                            className={`mkt-service-chip${on ? " active" : ""}`}
                            onClick={() => toggleService(srv)}
                          >
                            {on ? "✓ " : "+ "}
                            {srv}
                          </button>
                        );
                      })}
                      {profile.services
                        .filter((s) => !SERVICE_PRESETS.includes(s))
                        .map((custom) => (
                          <button
                            key={custom}
                            type="button"
                            className="mkt-service-chip active"
                            onClick={() => toggleService(custom)}
                          >
                            ✓ {custom}
                          </button>
                        ))}
                    </div>
                    <div className="input-group input-group-sm mt-2">
                      <input
                        className="form-control"
                        maxLength={26}
                        value={customService}
                        onChange={(e) => setCustomService(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            addCustomService();
                          }
                        }}
                        placeholder="Add custom service (e.g. Insulin Cold Chain)"
                      />
                      <button type="button" className="btn btn-outline-primary" onClick={addCustomService}>
                        Add
                      </button>
                    </div>
                  </>
                )}
              </div>
            </div>
          </div>

          {/* Right Live Stage */}
          <div className="col-12 col-lg-7 col-xl-8">
            <div className="mkt-hero-stage h-100 d-flex flex-column justify-content-between">
              {/* Stage Header */}
              <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
                <div>
                  <span className="badge text-bg-dark me-2">#{activeTemplate.code}</span>
                  <strong className="fs-6">{activeTemplate.name}</strong>
                  <span className="badge text-bg-light border text-dark ms-2">{activeTemplate.category}</span>
                </div>
                <div className="btn-group btn-group-sm" role="group" aria-label="Card side preview">
                  <button
                    type="button"
                    className={`btn ${previewSide === "front" ? "btn-brand" : "btn-outline-secondary bg-white"}`}
                    onClick={() => setPreviewSide("front")}
                  >
                    Front Side
                  </button>
                  <button
                    type="button"
                    className={`btn ${previewSide === "back" ? "btn-brand" : "btn-outline-secondary bg-white"}`}
                    onClick={() => setPreviewSide("back")}
                  >
                    Back Side
                  </button>
                  <button
                    type="button"
                    className={`btn ${previewSide === "both" ? "btn-brand" : "btn-outline-secondary bg-white"}`}
                    onClick={() => setPreviewSide("both")}
                  >
                    Front + Back
                  </button>
                </div>
              </div>

              {/* Card Canvas */}
              <div className="my-auto py-2">
                {previewSide === "both" ? (
                  <div className="mkt-dual-grid">
                    <div>
                      <div className="small fw-semibold text-muted mb-1">FRONT SIDE</div>
                      <div className="mkt-card-frame">
                        <BusinessCardSvg templateId={templateId} profile={profile} side="front" idPrefix="stage-f" svgRef={frontSvgRef} />
                      </div>
                    </div>
                    <div>
                      <div className="small fw-semibold text-muted mb-1">BACK SIDE (QR & SERVICES)</div>
                      <div className="mkt-card-frame">
                        <BusinessCardSvg templateId={templateId} profile={profile} side="back" idPrefix="stage-b" svgRef={backSvgRef} />
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="d-flex flex-column align-items-center">
                    <div className="mkt-card-frame">
                      <BusinessCardSvg
                        templateId={templateId}
                        profile={profile}
                        side={previewSide}
                        idPrefix={`stage-${previewSide}`}
                        svgRef={previewSide === "front" ? frontSvgRef : backSvgRef}
                      />
                    </div>
                    {/* Hidden off-screen render of the opposite side so export buttons for both sides always work */}
                    <div style={{ position: "absolute", width: 0, height: 0, overflow: "hidden", pointerEvents: "none" }} aria-hidden="true">
                      <BusinessCardSvg
                        templateId={templateId}
                        profile={profile}
                        side={previewSide === "front" ? "back" : "front"}
                        idPrefix="hidden-alt"
                        svgRef={previewSide === "front" ? backSvgRef : frontSvgRef}
                      />
                    </div>
                  </div>
                )}
              </div>

              {/* Action Toolbar */}
              <div className="d-flex flex-wrap align-items-center gap-2 pt-3 mt-3 border-top">
                <button
                  type="button"
                  className="btn btn-brand btn-sm"
                  disabled={!!busy}
                  onClick={() => void handleDownloadPng(previewSide === "back" ? "back" : "front")}
                >
                  {busy === "png-front" || busy === "png-back" ? "Rendering…" : `Download HD PNG (${previewSide === "back" ? "Back" : "Front"})`}
                </button>
                <button
                  type="button"
                  className="btn btn-outline-primary btn-sm bg-white"
                  disabled={!!busy}
                  onClick={() => void handleDownloadPng(previewSide === "back" ? "front" : "back")}
                >
                  Download {previewSide === "back" ? "Front" : "Back"} PNG
                </button>
                <button
                  type="button"
                  className="btn btn-success btn-sm"
                  disabled={!!busy}
                  onClick={() => void handleShareImage()}
                >
                  {busy === "share" ? "Preparing…" : "Share Card Image"}
                </button>
                <button
                  type="button"
                  className="btn btn-outline-success btn-sm bg-white"
                  onClick={() => shareOnWhatsApp(profile)}
                >
                  WhatsApp Text
                </button>

                {/* Print / PDF Dropdown */}
                <div className="position-relative">
                  <button
                    type="button"
                    className="btn btn-dark btn-sm"
                    onClick={() => setPrintMenuOpen((v) => !v)}
                  >
                    Print / Save PDF ▾
                  </button>
                  {printMenuOpen && (
                    <div
                      className="card shadow-lg position-absolute bottom-100 start-0 mb-1"
                      style={{ minWidth: 260, zIndex: 30 }}
                    >
                      <div className="list-group list-group-flush small">
                        <button
                          type="button"
                          className="list-group-item list-group-item-action"
                          onClick={() => triggerPrint("sheet-front")}
                        >
                          <strong>A4 Print Shop Sheet — 10 Fronts</strong>
                          <div className="text-muted">2×5 grid, exact 89×51mm with crop marks</div>
                        </button>
                        <button
                          type="button"
                          className="list-group-item list-group-item-action"
                          onClick={() => triggerPrint("sheet-both")}
                        >
                          <strong>A4 Print Shop Sheet — 10 Front + 10 Back</strong>
                          <div className="text-muted">2 pages for double-sided cardstock printing</div>
                        </button>
                        <button
                          type="button"
                          className="list-group-item list-group-item-action"
                          onClick={() => triggerPrint("single-both")}
                        >
                          <strong>Single Card Proof (Front + Back)</strong>
                          <div className="text-muted">1 Front + 1 Back centered on A4</div>
                        </button>
                        <button
                          type="button"
                          className="list-group-item list-group-item-action"
                          onClick={() => triggerPrint("single-front")}
                        >
                          <strong>Single Card Proof (Front Only)</strong>
                          <div className="text-muted">Exact 89×51mm preview</div>
                        </button>
                      </div>
                    </div>
                  )}
                </div>

                <div className="ms-auto d-flex flex-wrap gap-2">
                  <button
                    type="button"
                    className="btn btn-outline-secondary btn-sm bg-white"
                    onClick={() => handleDownloadSvg(previewSide === "back" ? "back" : "front")}
                    title="Vector SVG for CorelDRAW / Illustrator / Print Shop"
                  >
                    Vector SVG
                  </button>
                  <button
                    type="button"
                    className="btn btn-outline-secondary btn-sm bg-white"
                    onClick={() => downloadVCard(profile)}
                    title="Save phone contact (.vcf)"
                  >
                    Save .VCF
                  </button>
                  <button
                    type="button"
                    className="btn btn-outline-secondary btn-sm bg-white"
                    onClick={() => void handleCopyText()}
                  >
                    Copy Text
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* All 10 Designs Live Gallery */}
        <div className="card card-s">
          <div className="card-body">
            <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
              <div>
                <h5 className="mb-0 fw-bold">Choose from 10 World-Class Pharmacy Designs</h5>
                <div className="text-muted small">Every card below updates live with your pharmacy details. Click any card to customize, export, or print.</div>
              </div>
              <div className="d-flex flex-wrap align-items-center gap-2">
                <div className="btn-group btn-group-sm">
                  {(["All", "Luxury", "Clinical", "Modern", "Heritage", "24×7 Care"] as const).map((cat) => (
                    <button
                      key={cat}
                      type="button"
                      className={`btn ${categoryFilter === cat ? "btn-brand" : "btn-outline-secondary"}`}
                      onClick={() => setCategoryFilter(cat)}
                    >
                      {cat}
                    </button>
                  ))}
                </div>
                <div className="btn-group btn-group-sm">
                  <button
                    type="button"
                    className={`btn ${gallerySide === "front" ? "btn-dark" : "btn-outline-secondary"}`}
                    onClick={() => setGallerySide("front")}
                  >
                    Fronts
                  </button>
                  <button
                    type="button"
                    className={`btn ${gallerySide === "back" ? "btn-dark" : "btn-outline-secondary"}`}
                    onClick={() => setGallerySide("back")}
                  >
                    Backs
                  </button>
                </div>
              </div>
            </div>

            <div className="row g-3">
              {filteredTemplates.map((tpl) => {
                const selected = tpl.id === templateId;
                return (
                  <div className="col-12 col-sm-6 col-xl-4" key={tpl.id}>
                    <button
                      type="button"
                      className={`mkt-gallery-item w-100${selected ? " is-selected" : ""}`}
                      onClick={() => {
                        setTemplateId(tpl.id);
                        window.scrollTo({ top: 0, behavior: "smooth" });
                      }}
                    >
                      <div className="mkt-thumb-wrap mb-2">
                        <BusinessCardSvg
                          templateId={tpl.id}
                          profile={profile}
                          side={gallerySide}
                          idPrefix={`gal-${tpl.id}-${gallerySide}`}
                        />
                      </div>
                      <div className="d-flex align-items-center justify-content-between gap-2 px-1">
                        <div>
                          <div className="fw-bold small text-dark">
                            {tpl.code}. {tpl.name}
                          </div>
                          <div className="text-muted" style={{ fontSize: "0.75rem" }}>
                            {tpl.tagline}
                          </div>
                        </div>
                        <span className={`badge ${selected ? "text-bg-primary" : "text-bg-light text-dark border"}`}>
                          {selected ? "Active" : tpl.category}
                        </span>
                      </div>
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      {/* Dedicated Print Area (#printArea matches styles.css @media print) */}
      <div id="printArea" className="mkt-print-only">
        {(printLayout === "single-front" || printLayout === "single-both") && (
          <div className="mkt-print-single">
            <div>
              <div className="mkt-print-caption">
                {profile.shopName} — Business Card Front (89mm × 51mm)
              </div>
              <div className="mkt-print-card">
                <BusinessCardSvg templateId={templateId} profile={profile} side="front" idPrefix="pr-s-f" />
              </div>
            </div>
            {printLayout === "single-both" && (
              <div>
                <div className="mkt-print-caption">
                  {profile.shopName} — Business Card Back (89mm × 51mm)
                </div>
                <div className="mkt-print-card">
                  <BusinessCardSvg templateId={templateId} profile={profile} side="back" idPrefix="pr-s-b" />
                </div>
              </div>
            )}
          </div>
        )}

        {(printLayout === "sheet-front" || printLayout === "sheet-both") && (
          <>
            <div className="mkt-print-sheet">
              {Array.from({ length: 10 }, (_, idx) => (
                <div className="mkt-print-card" key={`pf-${idx}`}>
                  <BusinessCardSvg templateId={templateId} profile={profile} side="front" idPrefix={`pr-f-${idx}`} />
                </div>
              ))}
            </div>
            {printLayout === "sheet-both" && (
              <div className="mkt-print-sheet">
                {Array.from({ length: 10 }, (_, idx) => (
                  <div className="mkt-print-card" key={`pb-${idx}`}>
                    <BusinessCardSvg templateId={templateId} profile={profile} side="back" idPrefix={`pr-b-${idx}`} />
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
