import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { shrinkImage } from "../lib/image";
import { InvoiceEmailPreview, InvoiceRenderer } from "../invoice/InvoiceRenderer";
import {
  COLOR_PALETTES,
  DEFAULT_INVOICE_CONFIG,
  PAPER_OPTIONS,
  SAMPLE_INVOICE_DATA,
  type FontScale,
  type InvoiceTemplateConfig,
  type InvoiceTemplateMeta,
  type LogoPosition,
  type PaperSize,
} from "../invoice/types";
import { useToast } from "../ui/Toast";

interface ConfigResponse {
  success: boolean;
  config: InvoiceTemplateConfig;
  templates: InvoiceTemplateMeta[];
}

interface ShopSettingsRes {
  settings: { name: string; address: string; phone: string };
}

type StudioTab = "templates" | "branding" | "medical" | "print" | "footer";
type PreviewMode = "print" | "email";

const STUDIO_TABS: readonly { id: StudioTab; label: string }[] = [
  { id: "templates", label: "Templates (10)" },
  { id: "branding", label: "Logo & Photo" },
  { id: "medical", label: "Medical & Tax" },
  { id: "print", label: "Print & Dot-Matrix" },
  { id: "footer", label: "Footer & Email" },
];

export const INVOICE_CONFIG_KEY = ["invoice-templates", "config"];

export default function InvoiceTemplatesPane() {
  const { can } = useAuth();
  const canEdit = can("settings.edit");
  const toast = useToast();
  const qc = useQueryClient();

  const cfgQ = useQuery({
    queryKey: INVOICE_CONFIG_KEY,
    queryFn: () => api.get<ConfigResponse>("/api/invoice-templates/config"),
  });
  useToastOnError(cfgQ);

  const shopQ = useQuery({
    queryKey: ["shop", "settings"],
    queryFn: () => api.get<ShopSettingsRes>("/api/settings"),
  });

  const [tab, setTab] = useState<StudioTab>("templates");
  const [previewMode, setPreviewMode] = useState<PreviewMode>("print");
  const [catFilter, setCatFilter] = useState<string>("All");
  const [form, setForm] = useState<InvoiceTemplateConfig>(DEFAULT_INVOICE_CONFIG);
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    if (cfgQ.data?.config && !dirty) {
      setForm({ ...DEFAULT_INVOICE_CONFIG, ...cfgQ.data.config });
    }
  }, [cfgQ.data, dirty]);

  const save = useMutation({
    mutationFn: (payload: InvoiceTemplateConfig) =>
      api.put<ConfigResponse>("/api/invoice-templates/config", payload as unknown as Record<string, unknown>),
    onSuccess: (d) => {
      qc.setQueryData(INVOICE_CONFIG_KEY, d);
      setForm({ ...DEFAULT_INVOICE_CONFIG, ...d.config });
      setDirty(false);
      toast("Invoice template settings saved.", "success");
    },
    onError: (e) => toast(errorMessage(e), "error"),
  });

  const previewData = useMemo(() => {
    const s = shopQ.data?.settings;
    if (!s) return SAMPLE_INVOICE_DATA;
    return {
      ...SAMPLE_INVOICE_DATA,
      shop: {
        name: s.name || SAMPLE_INVOICE_DATA.shop.name,
        address: s.address || SAMPLE_INVOICE_DATA.shop.address,
        phone: s.phone || SAMPLE_INVOICE_DATA.shop.phone,
      },
    };
  }, [shopQ.data]);

  const templates = cfgQ.data?.templates ?? [];
  const filteredTemplates = useMemo(() => {
    if (catFilter === "All") return templates;
    if (catFilter === "A4") return templates.filter((t) => t.category.startsWith("A4"));
    return templates.filter((t) => t.category === catFilter);
  }, [templates, catFilter]);

  if (cfgQ.isLoading) {
    return <div className="text-muted py-4">Loading invoice template settings…</div>;
  }

  const set = <K extends keyof InvoiceTemplateConfig>(k: K, v: InvoiceTemplateConfig[K]) => {
    setForm((cur) => ({ ...cur, [k]: v }));
    setDirty(true);
  };

  const selectTemplate = (t: InvoiceTemplateMeta) => {
    setForm((cur) => ({
      ...cur,
      template_id: t.id,
      paper_size: t.paper_default,
      primary_color: t.primary_color,
      accent_color: t.accent_color,
      preprinted_mode: t.id === "dot-matrix-preprinted" ? true : cur.preprinted_mode && t.is_dot_matrix,
    }));
    setDirty(true);
  };

  const handleImageUpload = async (field: "logo_data_url" | "shop_photo_data_url", file?: File) => {
    if (!file) return;
    try {
      const dataUrl = await shrinkImage(file, field === "logo_data_url" ? 360 : 520, 0.84);
      set(field, dataUrl);
      if (field === "logo_data_url") set("show_logo", true);
      if (field === "shop_photo_data_url") set("show_shop_photo", true);
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  };

  return (
    <>
      <div className="d-flex flex-wrap align-items-center gap-2 mb-2">
        <h5 className="mb-0">Invoice Templates</h5>
        <span className="badge text-bg-secondary">Works Local &amp; Cloud</span>
        {dirty && <span className="badge text-bg-warning">Unsaved changes</span>}
        <div className="ms-auto d-flex gap-2 flex-wrap">
          <button
            type="button"
            className="btn btn-outline-secondary btn-sm"
            onClick={() => window.print()}
          >
            Print Test
          </button>
          {canEdit && (
            <>
              <button
                type="button"
                className="btn btn-outline-danger btn-sm"
                disabled={save.isPending}
                onClick={() => {
                  setForm(DEFAULT_INVOICE_CONFIG);
                  setDirty(true);
                }}
              >
                Reset Defaults
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={!dirty || save.isPending}
                onClick={() => save.mutate(form)}
              >
                {save.isPending ? "Saving…" : "Save settings"}
              </button>
            </>
          )}
        </div>
      </div>

      <ul className="nav nav-tabs mb-3 flex-wrap">
        {STUDIO_TABS.map((t) => (
          <li className="nav-item" key={t.id}>
            <button
              type="button"
              className={`nav-link${tab === t.id ? " active" : ""}`}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          </li>
        ))}
      </ul>

      <div className="row g-3">
        {/* Left Configuration Column */}
        <div className="col-12 col-xl-5 no-print">
          {tab === "templates" && (
            <div className="card">
              <div className="card-body">
                <div className="d-flex gap-1 flex-wrap mb-3">
                  {["All", "A4", "Dot-Matrix", "Thermal POS"].map((c) => (
                    <button
                      key={c}
                      type="button"
                      className={`btn btn-sm ${catFilter === c ? "btn-dark" : "btn-outline-secondary"}`}
                      onClick={() => setCatFilter(c)}
                    >
                      {c}
                    </button>
                  ))}
                </div>

                <div className="d-flex flex-column gap-2" style={{ maxHeight: 420, overflowY: "auto" }}>
                  {filteredTemplates.map((t) => {
                    const active = form.template_id === t.id;
                    return (
                      <button
                        key={t.id}
                        type="button"
                        disabled={!canEdit}
                        onClick={() => selectTemplate(t)}
                        className={`text-start p-2 rounded border ${
                          active ? "border-primary bg-primary bg-opacity-10" : "bg-white"
                        }`}
                      >
                        <div className="d-flex align-items-center justify-content-between gap-2">
                          <div className="d-flex align-items-center gap-2">
                            <span
                              style={{
                                width: 14,
                                height: 14,
                                borderRadius: 4,
                                background: t.primary_color,
                                display: "inline-block",
                                border: "1px solid rgba(0,0,0,0.2)",
                              }}
                            />
                            <strong className="small">{t.name}</strong>
                          </div>
                          <span className="badge text-bg-light border">{t.category}</span>
                        </div>
                        <div className="text-muted mt-1" style={{ fontSize: "0.78rem" }}>
                          {t.description}
                        </div>
                      </button>
                    );
                  })}
                </div>

                <hr />
                <div className="small fw-semibold mb-2">Color Theme</div>
                <div className="d-flex flex-wrap gap-1 mb-2">
                  {COLOR_PALETTES.map((p) => (
                    <button
                      key={p.name}
                      type="button"
                      disabled={!canEdit}
                      title={p.name}
                      className="btn btn-sm btn-outline-secondary d-flex align-items-center gap-1"
                      onClick={() => {
                        set("primary_color", p.primary);
                        set("accent_color", p.accent);
                      }}
                    >
                      <span style={{ width: 12, height: 12, borderRadius: 3, background: p.primary, display: "inline-block" }} />
                      <span style={{ fontSize: "0.75rem" }}>{p.name}</span>
                    </button>
                  ))}
                </div>
                <div className="row g-2">
                  <div className="col-6">
                    <label className="form-label small mb-1">Primary Color</label>
                    <input
                      type="color"
                      className="form-control form-control-color w-100"
                      disabled={!canEdit}
                      value={form.primary_color}
                      onChange={(e) => set("primary_color", e.target.value)}
                    />
                  </div>
                  <div className="col-6">
                    <label className="form-label small mb-1">Accent Color</label>
                    <input
                      type="color"
                      className="form-control form-control-color w-100"
                      disabled={!canEdit}
                      value={form.accent_color}
                      onChange={(e) => set("accent_color", e.target.value)}
                    />
                  </div>
                </div>
              </div>
            </div>
          )}

          {tab === "branding" && (
            <div className="card">
              <div className="card-body">
                <div className="mb-3">
                  <label className="form-label fw-semibold mb-1">Shop Logo</label>
                  <div className="d-flex align-items-center gap-2 flex-wrap">
                    {form.logo_data_url && (
                      <img src={form.logo_data_url} alt="Logo" style={{ height: 48, borderRadius: 4, border: "1px solid #dee2e6" }} />
                    )}
                    <input
                      type="file"
                      accept="image/png,image/jpeg,image/webp"
                      className="form-control form-control-sm"
                      disabled={!canEdit}
                      onChange={(e) => void handleImageUpload("logo_data_url", e.target.files?.[0])}
                    />
                    {form.logo_data_url && canEdit && (
                      <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => set("logo_data_url", "")}>
                        Remove Logo
                      </button>
                    )}
                  </div>
                  <div className="form-check mt-2">
                    <input
                      id="chkShowLogo"
                      className="form-check-input"
                      type="checkbox"
                      disabled={!canEdit}
                      checked={form.show_logo}
                      onChange={(e) => set("show_logo", e.target.checked)}
                    />
                    <label className="form-check-label small" htmlFor="chkShowLogo">
                      Show logo on invoice &amp; PDF
                    </label>
                  </div>
                </div>

                <div className="mb-3">
                  <label className="form-label fw-semibold mb-1">Shop Photo (Storefront / Owner / Stamp)</label>
                  <div className="d-flex align-items-center gap-2 flex-wrap">
                    {form.shop_photo_data_url && (
                      <img src={form.shop_photo_data_url} alt="Shop" style={{ height: 48, borderRadius: 4, border: "1px solid #dee2e6" }} />
                    )}
                    <input
                      type="file"
                      accept="image/png,image/jpeg,image/webp"
                      className="form-control form-control-sm"
                      disabled={!canEdit}
                      onChange={(e) => void handleImageUpload("shop_photo_data_url", e.target.files?.[0])}
                    />
                    {form.shop_photo_data_url && canEdit && (
                      <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => set("shop_photo_data_url", "")}>
                        Remove Photo
                      </button>
                    )}
                  </div>
                  <div className="form-check mt-2">
                    <input
                      id="chkShowPhoto"
                      className="form-check-input"
                      type="checkbox"
                      disabled={!canEdit}
                      checked={form.show_shop_photo}
                      onChange={(e) => set("show_shop_photo", e.target.checked)}
                    />
                    <label className="form-check-label small" htmlFor="chkShowPhoto">
                      Show shop photo in header
                    </label>
                  </div>
                </div>

                <div className="mb-2">
                  <label className="form-label small mb-1">Logo Alignment</label>
                  <select
                    className="form-select form-select-sm"
                    disabled={!canEdit}
                    value={form.logo_position}
                    onChange={(e) => set("logo_position", e.target.value as LogoPosition)}
                  >
                    <option value="left">Left</option>
                    <option value="center">Center</option>
                    <option value="right">Right</option>
                  </select>
                </div>

                <div className="mb-2">
                  <label className="form-label small mb-1">Store Tagline</label>
                  <input
                    className="form-control form-control-sm"
                    disabled={!canEdit}
                    maxLength={120}
                    placeholder="e.g. 24x7 Trusted Chemist & Druggist"
                    value={form.tagline}
                    onChange={(e) => set("tagline", e.target.value)}
                  />
                </div>
              </div>
            </div>
          )}

          {tab === "medical" && (
            <div className="card">
              <div className="card-body">
                <div className="mb-2">
                  <label className="form-label small mb-1">GSTIN</label>
                  <input
                    className="form-control form-control-sm"
                    disabled={!canEdit}
                    maxLength={30}
                    placeholder="e.g. 27AABCU9603R1ZM"
                    value={form.gstin}
                    onChange={(e) => set("gstin", e.target.value)}
                  />
                </div>
                <div className="mb-2">
                  <label className="form-label small mb-1">Drug License No. (D.L. No.)</label>
                  <input
                    className="form-control form-control-sm"
                    disabled={!canEdit}
                    maxLength={80}
                    placeholder="e.g. MH-MZ4-123456 / 123457"
                    value={form.dl_no}
                    onChange={(e) => set("dl_no", e.target.value)}
                  />
                </div>
                <div className="mb-3">
                  <label className="form-label small mb-1">FSSAI / Reg No. (optional)</label>
                  <input
                    className="form-control form-control-sm"
                    disabled={!canEdit}
                    maxLength={40}
                    value={form.fssai_no}
                    onChange={(e) => set("fssai_no", e.target.value)}
                  />
                </div>

                <div className="fw-semibold small mb-2">Invoice Columns &amp; Sections</div>
                {(
                  [
                    ["show_batch_expiry", "Show Batch No & Expiry Date"],
                    ["show_gst_col", "Show Item GST % Column"],
                    ["show_barcode", "Show Barcode / Code"],
                    ["show_doctor", "Show Doctor Name & Reg No"],
                    ["show_amount_words", "Show Amount in Words (Rupees)"],
                    ["show_signature", "Show Authorised Signatory Box"],
                  ] as const
                ).map(([k, lbl]) => (
                  <div className="form-check mb-1" key={k}>
                    <input
                      id={`chk_${k}`}
                      className="form-check-input"
                      type="checkbox"
                      disabled={!canEdit}
                      checked={form[k]}
                      onChange={(e) => set(k, e.target.checked)}
                    />
                    <label className="form-check-label small" htmlFor={`chk_${k}`}>
                      {lbl}
                    </label>
                  </div>
                ))}
              </div>
            </div>
          )}

          {tab === "print" && (
            <div className="card">
              <div className="card-body">
                <div className="mb-3">
                  <label className="form-label small fw-semibold mb-1">Default Paper Size</label>
                  <select
                    className="form-select form-select-sm"
                    disabled={!canEdit}
                    value={form.paper_size}
                    onChange={(e) => set("paper_size", e.target.value as PaperSize)}
                  >
                    {PAPER_OPTIONS.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="mb-3">
                  <label className="form-label small fw-semibold mb-1">Font Size Scale</label>
                  <select
                    className="form-select form-select-sm"
                    disabled={!canEdit}
                    value={form.font_scale}
                    onChange={(e) => set("font_scale", e.target.value as FontScale)}
                  >
                    <option value="compact">Compact (fits more items)</option>
                    <option value="normal">Normal</option>
                    <option value="large">Large (easier to read)</option>
                  </select>
                </div>

                <div className="p-2 rounded border bg-light">
                  <div className="form-check mb-2">
                    <input
                      id="chkPreprinted"
                      className="form-check-input"
                      type="checkbox"
                      disabled={!canEdit}
                      checked={form.preprinted_mode}
                      onChange={(e) => set("preprinted_mode", e.target.checked)}
                    />
                    <label className="form-check-label small fw-semibold" htmlFor="chkPreprinted">
                      Pre-Printed Dot-Matrix Stationery Mode
                    </label>
                  </div>
                  <div className="text-muted small mb-2">
                    Hides the shop header so it aligns cleanly on pre-printed medical bill pads.
                  </div>
                  <label className="form-label small mb-1">
                    Top Margin Offset: <strong>{form.preprinted_top_mm} mm</strong>
                  </label>
                  <input
                    type="range"
                    className="form-range"
                    min={0}
                    max={80}
                    disabled={!canEdit || !form.preprinted_mode}
                    value={form.preprinted_top_mm}
                    onChange={(e) => set("preprinted_top_mm", Number(e.target.value))}
                  />
                </div>
              </div>
            </div>
          )}

          {tab === "footer" && (
            <div className="card">
              <div className="card-body">
                <div className="mb-2">
                  <label className="form-label small mb-1">UPI ID (printed on bill &amp; email)</label>
                  <input
                    className="form-control form-control-sm"
                    disabled={!canEdit}
                    maxLength={80}
                    placeholder="e.g. mediverse@okicici"
                    value={form.upi_id}
                    onChange={(e) => set("upi_id", e.target.value)}
                  />
                </div>
                <div className="mb-2">
                  <label className="form-label small mb-1">Bank Details (optional)</label>
                  <textarea
                    className="form-control form-control-sm"
                    rows={2}
                    disabled={!canEdit}
                    maxLength={240}
                    value={form.bank_details}
                    onChange={(e) => set("bank_details", e.target.value)}
                  />
                </div>
                <div className="mb-2">
                  <label className="form-label small mb-1">Terms &amp; Conditions</label>
                  <textarea
                    className="form-control form-control-sm"
                    rows={2}
                    disabled={!canEdit}
                    maxLength={500}
                    value={form.terms_text}
                    onChange={(e) => set("terms_text", e.target.value)}
                  />
                </div>
                <div className="mb-2">
                  <label className="form-label small mb-1">Footer Thank-You Note</label>
                  <input
                    className="form-control form-control-sm"
                    disabled={!canEdit}
                    maxLength={240}
                    value={form.footer_note}
                    onChange={(e) => set("footer_note", e.target.value)}
                  />
                </div>
                <hr />
                <div className="mb-2">
                  <label className="form-label small mb-1">Email Subject Template</label>
                  <input
                    className="form-control form-control-sm"
                    disabled={!canEdit}
                    maxLength={180}
                    value={form.email_subject_tpl}
                    onChange={(e) => set("email_subject_tpl", e.target.value)}
                  />
                  <div className="form-text">Placeholders: {"{invoice_no}"}, {"{store_name}"}</div>
                </div>
                <div className="mb-2">
                  <label className="form-label small mb-1">Email Intro Message</label>
                  <textarea
                    className="form-control form-control-sm"
                    rows={2}
                    disabled={!canEdit}
                    maxLength={400}
                    value={form.email_intro}
                    onChange={(e) => set("email_intro", e.target.value)}
                  />
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Right Live Preview Column */}
        <div className="col-12 col-xl-7">
          <div className="d-flex align-items-center gap-2 mb-2 no-print">
            <strong>Live Preview</strong>
            <div className="btn-group btn-group-sm">
              <button
                type="button"
                className={`btn btn-outline-secondary${previewMode === "print" ? " active" : ""}`}
                onClick={() => setPreviewMode("print")}
              >
                Print / PDF Layout
              </button>
              <button
                type="button"
                className={`btn btn-outline-secondary${previewMode === "email" ? " active" : ""}`}
                onClick={() => setPreviewMode("email")}
              >
                Email HTML
              </button>
            </div>
            <span className="ms-auto badge text-bg-light border">
              {PAPER_OPTIONS.find((p) => p.id === form.paper_size)?.label ?? form.paper_size}
            </span>
          </div>

          <div
            id="printArea"
            className="border rounded p-3"
            style={{ background: "#e2e8f0", maxHeight: 680, overflowY: "auto" }}
          >
            {previewMode === "print" ? (
              <InvoiceRenderer data={previewData} config={form} />
            ) : (
              <InvoiceEmailPreview data={previewData} config={form} />
            )}
          </div>
        </div>
      </div>
    </>
  );
}
