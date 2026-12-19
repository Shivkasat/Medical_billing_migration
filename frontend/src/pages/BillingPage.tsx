import { useEffect, useRef, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";
import { api, errorMessage } from "../lib/api";
import { fc, r2 } from "../lib/format";
import { useDebounced, useToastOnError } from "../lib/hooks";
import { useDoctorsAll, useMergedCustomers, useProductsAll, type Doctor, type Product } from "../lib/queries";
import { formatMedicineQuantity, type Customer, type DraftBill, type InvoiceData } from "../lib/sales";
import InvoiceModal from "../ui/InvoiceModal";
import Modal from "../ui/Modal";
import ProductAutocomplete from "../ui/ProductAutocomplete";
import TypeAhead from "../ui/TypeAhead";
import { useToast } from "../ui/Toast";
import { generateEventId } from "../lib/barcodeIntel";
import type { ScanResolveResult } from "../lib/scannerTypes";
import { useDesktopScannerBridge } from "../lib/useDesktopScannerBridge";
import BarcodeCameraScanner from "../ui/BarcodeCameraScanner";
import ConnectScannerModal from "../ui/ConnectScannerModal";
import UnknownBarcodeModal from "../ui/UnknownBarcodeModal";

// Port of the legacy Billing / POS tab (templates/client/index.html: markup L199-L334, JS L1061-L1140 init / barcode,
// L1140-L1160 addToBill, L1318-L1348 add / tile mode, L1350-L1535 tiles / items / summary / split / generate / reset,
// L1537-L1612 drafts, L1614-L1634 repeat). Voice entry is deferred (button disabled); OCR is a Purchases feature.
// Differences: typing in the product box clears the picked product (same as the Purchases autocomplete, A41).

interface BillItem {
  product_id: number;
  name: string;
  imei: string;
  barcode: string;
  price: number;
  gst_percent: number;
  tablets_per_strip?: number | null;
  qty: number;
  stock: number;
}
interface SplitRow {
  key: number;
  mode: string;
  amount: string;
}

// Legacy global `lastSaleId` — survives tab switches within one page load.
let lastSaleId: number | null = null;

function StripQuantity({ item, size, onChange }: { item: BillItem; size: number; onChange: (quantity: number) => boolean }) {
  const [strips, setStrips] = useState(String(Math.floor(item.qty / size)));
  const [loose, setLoose] = useState(String(item.qty % size));
  useEffect(() => {
    setStrips(String(Math.floor(item.qty / size)));
    setLoose(String(item.qty % size));
  }, [item.qty, size]);
  function commit() {
    const first = Number(strips);
    const second = Number(loose);
    if (first >= 0 && second >= 0 && Number.isInteger(first) && Number.isInteger(second) && onChange(first * size + second)) return;
    setStrips(String(Math.floor(item.qty / size)));
    setLoose(String(item.qty % size));
  }
  return (
    <div className="d-flex gap-1">
      <label className="small flex-fill">Strips
        <input type="number" className="form-control form-control-sm" min={0} step={1} aria-label={`Strips of ${item.name}`}
          value={strips} onChange={(e) => setStrips(e.target.value)} onBlur={commit} />
      </label>
      <label className="small flex-fill">Loose
        <input type="number" className="form-control form-control-sm" min={0} step={1} aria-label={`Loose tablets of ${item.name}`}
          value={loose} onChange={(e) => setLoose(e.target.value)} onBlur={commit} />
      </label>
    </div>
  );
}

export default function BillingPage() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();

  const products = useProductsAll();
  useToastOnError(products);
  const invoiceNo = useQuery({
    queryKey: ["billing", "invoice-no"],
    queryFn: () => api.get<{ invoice_no: string }>("/api/billing/new-invoice-no"),
    staleTime: 0,
    refetchOnMount: "always",
  });
  useToastOnError(invoiceNo);
  const drafts = useQuery({ queryKey: ["drafts"], queryFn: () => api.get<{ drafts: DraftBill[] }>("/api/drafts") });
  const draftCount = drafts.data?.drafts.length ?? 0;
  const list: Product[] = products.data?.products ?? [];
  // D34: type-ahead lists (saved + bill-made customers, doctors). Free text stays allowed, so bills still make customers exactly as before.
  const customerList: Customer[] = useMergedCustomers().data?.customers ?? [];
  const doctorList: Doctor[] = useDoctorsAll().data?.doctors ?? [];

  const [items, setItems] = useState<BillItem[]>([]);
  const submitting = useRef(false);
  const [custName, setCustName] = useState("");
  const [custPhone, setCustPhone] = useState("");
  const [custEmail, setCustEmail] = useState("");   // optional: saved to the customer so "Email bill" sends without asking
  const { can } = useAuth();
  const canEmail = can("notifications.invoice_email");
  const [docName, setDocName] = useState("");   // D34 - optional doctor on the bill (not kept by Hold / drafts)
  const [docReg, setDocReg] = useState("");
  const [discount, setDiscount] = useState("0");
  const [discountType, setDiscountType] = useState("amount");
  const [gst, setGst] = useState("0");
  const [itemGst, setItemGst] = useState(true);
  const [payMode, setPayMode] = useState("Cash");
  const [splits, setSplits] = useState<SplitRow[]>([]);
  const splitKey = useRef(1);
  const [barcode, setBarcode] = useState("");
  const [tile, setTile] = useState(false);
  const [tileFilter, setTileFilter] = useState("");
  const [searchText, setSearchText] = useState("");
  const [picked, setPicked] = useState<Product | null>(null);
  const [addQty, setAddQty] = useState("1");
  const [invoiceId, setInvoiceId] = useState<number | null>(null);
  const [draftsOpen, setDraftsOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [editId, setEditId] = useState<number | null>(null);   // History -> Sales -> Edit: this same screen, filled with the saved bill
  const [editToken, setEditToken] = useState<string | null>(null);
  const [editInvoice, setEditInvoice] = useState("");
  const [draftToken, setDraftToken] = useState<string>(() => generateEventId());
  const [scannerModalOpen, setScannerModalOpen] = useState(false);
  const [cameraModalOpen, setCameraModalOpen] = useState(false);
  const [unknownScan, setUnknownScan] = useState<ScanResolveResult | null>(null);
  const [batchChoiceScan, setBatchChoiceScan] = useState<ScanResolveResult | null>(null);

  // ── summary (legacy calcDiscount / updateBillSummary) ─────────────
  const subtotal = r2(items.reduce((s, i) => s + r2(i.price * i.qty), 0));
  const dv = parseFloat(discount) || 0;
  const discountAmt = r2(Math.max(0, discountType === "percent" ? Math.min((subtotal * dv) / 100, subtotal) : Math.min(dv, subtotal)));
  const gstPct = parseFloat(gst) || 0;
  const taxable = Math.max(subtotal - discountAmt, 0);
  let runningPaise = 0;
  let allocated = 0;
  const itemRates = new Map<number, number>();
  const subtotalPaise = Math.round(subtotal * 100);
  for (const item of items) {
    const amount = Math.round(r2(item.price * item.qty) * 100);
    runningPaise += amount;
    const cumulative = subtotalPaise ? Math.round(Math.round(discountAmt * 100) * runningPaise / subtotalPaise) : 0;
    const tax = Math.round((amount - (cumulative - allocated)) * item.gst_percent / 100) / 100;
    itemRates.set(item.gst_percent, r2((itemRates.get(item.gst_percent) ?? 0) + tax));
    allocated = cumulative;
  }
  const gstAmt = itemGst ? r2([...itemRates.values()].reduce((sum, tax) => sum + tax, 0)) : r2((taxable * gstPct) / 100);
  const grand = r2(taxable + gstAmt);
  const splitRemaining = r2(grand - r2(splits.reduce((s, r) => s + (parseFloat(r.amount) || 0), 0)));

  function newItem(p: Product, qty: number): BillItem {
    return {
      product_id: p.id,
      name: p.name,
      imei: p.imei || "",
      barcode: p.barcode || "",
      price: p.selling_price ?? 0,
      gst_percent: p.gst_percent || 0,
      tablets_per_strip: p.tablets_per_strip,
      qty,
      stock: p.stock_qty,
    };
  }

  function addToBill(p: Product, qty: number) {
    const ex = items.find((i) => i.product_id === p.id);
    if (ex) {
      if (ex.qty + qty > Math.max(ex.stock, p.stock_qty)) {
        toast(`Only ${Math.max(ex.stock, p.stock_qty)} available for ${p.name}.`, "warning");
        return;
      }
      setItems((current) => current.map((i) => (i.product_id === p.id ? { ...i, qty: Math.min(i.qty + qty, Math.max(i.stock, p.stock_qty)) } : i)));
    } else {
      setItems((current) => {
        const existing = current.find((i) => i.product_id === p.id);
        return existing ? current.map((i) => i.product_id === p.id ? { ...i, qty: Math.min(i.qty + qty, Math.max(i.stock, p.stock_qty)) } : i) : [...current, newItem(p, qty)];
      });
    }
    toast(`${p.name} added.`, "info");
  }
  const addRef = useRef(addToBill);
  addRef.current = addToBill;

  // Pre-fill the email already saved for this phone number.
  useEffect(() => {
    const ph = custPhone.trim();
    if (!canEmail || ph.length < 8) return;
    let active = true;
    const h = window.setTimeout(() => {
      api.get<{ email: string }>(`/api/email/contact?phone=${encodeURIComponent(ph)}`).then((r) => { if (active && r.email) setCustEmail((cur) => cur || r.email); }).catch(() => undefined);
    }, 450);
    return () => { active = false; window.clearTimeout(h); };
  }, [custPhone, canEmail]);

  function resetBill() {
    setItems([]);
    setSplits([]);
    setCustName("");
    setCustPhone("");
    setCustEmail("");
    setDocName("");
    setDocReg("");
    setDiscount("0");
    setGst("0");
    setItemGst(true);
    setDiscountType("amount");
    setPayMode("Cash");
    setBarcode("");
    setSearchText("");
    setPicked(null);
    setAddQty("1");
    setDraftToken(generateEventId());
  }

  function applyResolvedScan(res: ScanResolveResult): { accepted: boolean; message: string; qtyInBill?: number } {
    if (!res.found || !res.product) {
      if (res.status === "not_found") {
        setUnknownScan(res);
        return { accepted: false, message: "Product not found." };
      }
      toast(res.detail || "Scan rejected.", "warning");
      return { accepted: false, message: res.detail || "Scan rejected." };
    }
    if (res.status === "out_of_stock" || res.status === "expired") {
      toast(res.detail || `${res.product.name} unavailable.`, "warning");
      return { accepted: false, message: res.detail || "Unavailable." };
    }
    if (res.requires_batch_choice && (res.batches?.length ?? 0) > 1) {
      setBatchChoiceScan(res);
      return { accepted: true, message: "Select batch on counter." };
    }
    const p: Product = {
      id: res.product.id,
      name: res.product.name,
      brand: res.product.brand ?? "",
      category: "",
      imei: "",
      barcode: res.product.barcode ?? "",
      warranty_months: 0,
      purchase_price: res.product.purchase_price,
      selling_price: res.selected_batch?.mrp ?? res.product.selling_price,
      stock_qty: res.selected_batch ? res.selected_batch.qty_remaining : res.product.stock_qty,
      gst_percent: res.product.gst_percent,
      low_stock_threshold: 0,
      supplier_id: null,
      created_at: null,
      hsn_code: res.product.hsn_code ?? null,
      pack_size: res.product.pack_size ?? null,
      tablets_per_strip: res.product.tablets_per_strip,
      shelf_location: res.product.shelf_location,
      mfg_code: null,
    };
    const existing = items.find((i) => i.product_id === p.id);
    if (existing && res.auto_increment_qty === false) {
      toast(`${p.name} is already in bill.`, "info");
      return { accepted: true, message: `${p.name} already in bill`, qtyInBill: existing.qty };
    }
    if (existing && existing.qty + 1 > Math.max(existing.stock, p.stock_qty)) {
      toast(`Only ${Math.max(existing.stock, p.stock_qty)} available for ${p.name}.`, "warning");
      return { accepted: false, message: "Insufficient stock." };
    }
    addRef.current(p, 1);
    return { accepted: true, message: `Added ${p.name}`, qtyInBill: existing ? existing.qty + 1 : 1 };
  }

  const scannerBridge = useDesktopScannerBridge({
    module: "retail_billing",
    draftToken,
    onScanReceived: applyResolvedScan,
  });

  async function resolveDirectScan(rawCode: string, format = "CAMERA") {
    try {
      const res = await api.post<{ success: boolean } & ScanResolveResult>("/api/scanner/resolve", {
        raw_code: rawCode,
        barcode_format: format,
        module: "retail_billing",
      });
      applyResolvedScan(res);
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }

  // ── barcode scanner: 350 ms after the last keystroke ───────────────
  const debouncedBarcode = useDebounced(barcode.trim(), 350);
  useEffect(() => {
    if (!debouncedBarcode) return;
    let alive = true;
    api
      .get<{ product: Product }>(`/api/products/barcode/${encodeURIComponent(debouncedBarcode)}`)
      .then(({ product: p }) => {
        if (!alive) return;
        if (p.stock_qty <= 0) toast(`${p.name} out of stock.`, "warning");
        else addRef.current(p, 1);
        setBarcode("");
      })
      .catch((e) => alive && toast(errorMessage(e), "error"));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedBarcode]);

  function addSelected() {
    if (!picked) return toast("Select a product.", "error");
    const qty = parseInt(addQty, 10) || 0;
    if (qty <= 0) return toast("Quantity must be > 0.", "error");
    if (qty > picked.stock_qty) return toast(`Only ${picked.stock_qty} available.`, "error");
    addToBill(picked, qty);
    setSearchText("");
    setPicked(null);
    setAddQty("1");
  }

  /** Returns false (after a toast) when the quantity is rejected, so the input can snap back. */
  function setQty(idx: number, val: string): boolean {
    const qty = Number(val);
    const it = items[idx];
    if (!Number.isSafeInteger(qty) || qty <= 0) {
      toast("Enter a whole quantity greater than zero.", "error");
      return false;
    }
    if (qty > it.stock) {
      toast(`Only ${it.stock} available.`, "error");
      return false;
    }
    setItems((current) => current.map((x) => x.product_id === it.product_id ? { ...x, qty } : x));
    return true;
  }

  // ── generate bill ──────────────────────────────────────────────────
  async function generate(openInvoice = true) {
    if (submitting.current) return;
    if (!items.length) return toast("Add at least one product.", "error");
    let payment_splits: { mode: string; amount: number }[] = [];
    if (payMode === "Split") {
      payment_splits = splits.map((r) => ({ mode: r.mode, amount: parseFloat(r.amount) || 0 })).filter((r) => r.amount > 0);
      if (!payment_splits.length) return toast("Add at least one split payment amount.", "error");
    }
    submitting.current = true;
    setBusy(true);
    try {
      const d = await api.post<{ sale_id: number; invoice_no: string }>("/api/sales", {
        customer_name: custName.trim(),
        customer_phone: custPhone.trim(),
        doctor_name: docName.trim(),
        doctor_reg_no: docReg.trim(),
        discount_type: discountType,
        discount_value: dv,
        gst_percent: gstPct,
        gst_by_item: itemGst,
        payment_mode: payMode,
        payment_splits,
        is_due: payMode === "Due",
        items: items.map((i) => ({ product_id: i.product_id, quantity: i.qty })),
      });
      lastSaleId = d.sale_id;
      const em = custEmail.trim();
      if (em && custPhone.trim() && canEmail) {   // keep the address with the customer (by phone) for "Email bill" and reminders
        try { await api.put("/api/email/contacts", { phone: custPhone.trim(), email: em }); }
        catch (e) { toast(`Bill saved, but the email address was not saved: ${errorMessage(e)}`, "error"); }
      }
      toast(openInvoice ? `Bill ${d.invoice_no} generated!` : `Bill ${d.invoice_no} saved.`, "success");
      resetBill();
      void queryClient.invalidateQueries({ queryKey: ["billing", "invoice-no"] });
      void queryClient.invalidateQueries({ queryKey: ["products"] });
      void queryClient.invalidateQueries({ queryKey: ["sales"] });
      void queryClient.invalidateQueries({ queryKey: ["customers"] });
      if (openInvoice) setInvoiceId(d.sale_id);   // "Save" = same bill, without opening the invoice
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  // ── edit a saved bill (History -> Sales -> Edit) ───────────────────
  async function loadForEdit(id: number) {
    try {
      const d = await api.get<InvoiceData>(`/api/sales/${id}`);
      resetBill();
      setEditId(id);
      setEditInvoice(d.sale.invoice_no);
      setEditToken(d.sale.edit_token ?? null);
      setItems(
        d.items.filter((it) => it.product_id).map((it): BillItem => ({
          product_id: it.product_id as number, name: it.product_name, imei: it.imei || "", barcode: it.barcode || "",
          price: it.unit_price, gst_percent: it.item_gst_percent || 0, qty: it.quantity,
          tablets_per_strip: it.tablets_per_strip,
          stock: (list.find((p) => p.id === it.product_id)?.stock_qty ?? 0) + it.quantity,   // this bill's own units are free to re-use
        })),
      );
      setCustName(d.sale.customer_name || "");
      setCustPhone(d.sale.customer_phone || "");
      setDocName(d.sale.doctor_name || "");
      setDocReg(d.sale.doctor_reg_no || "");
      setGst(String(d.sale.gst_percent || 0));
      setItemGst(!!d.sale.gst_by_item);
      setDiscountType(d.sale.discount_type || "amount");
      setDiscount(String(d.sale.discount_value || 0));
      const mode = d.sale.payment_mode || "Cash";
      setPayMode(mode);
      if (mode === "Split") setSplits(d.payments.filter((p) => p.note === "Split payment").map((p) => ({ key: splitKey.current++, mode: p.mode || "Cash", amount: String(p.amount) })));
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }

  function leaveEdit() {
    setEditId(null);
    resetBill();
    navigate("/history");
  }

  async function saveEdit() {
    if (submitting.current) return;
    if (editId === null) return;
    if (!items.length) return toast("Add at least one product.", "error");
    let payment_splits: { mode: string; amount: number }[] = [];
    if (payMode === "Split") {
      payment_splits = splits.map((r) => ({ mode: r.mode, amount: parseFloat(r.amount) || 0 })).filter((r) => r.amount > 0);
      if (!payment_splits.length) return toast("Add at least one split payment amount.", "error");
    }
    submitting.current = true;
    setBusy(true);
    try {
      const d = await api.put<{ invoice_no: string }>(`/api/sales/${editId}`, {
        edit_token: editToken,
        customer_name: custName.trim(), customer_phone: custPhone.trim(), doctor_name: docName.trim(), doctor_reg_no: docReg.trim(),
        discount_type: discountType, discount_value: dv, gst_percent: gstPct, payment_mode: payMode, payment_splits, is_due: payMode === "Due",
        items: items.map((i) => ({ product_id: i.product_id, quantity: i.qty })),
      });
      const em = custEmail.trim();
      if (em && custPhone.trim() && canEmail) {
        try { await api.put("/api/email/contacts", { phone: custPhone.trim(), email: em }); } catch { /* the bill itself is saved */ }
      }
      toast(`Bill ${d.invoice_no} updated.`, "success");
      void queryClient.invalidateQueries({ queryKey: ["products"] });
      void queryClient.invalidateQueries({ queryKey: ["sales"] });
      void queryClient.invalidateQueries({ queryKey: ["customers"] });
      setEditId(null);
      resetBill();
      navigate("/history");
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  // ── hold / drafts ──────────────────────────────────────────────────
  async function hold() {
    if (!items.length) return toast("Nothing to save as draft.", "warning");
    const label = custName.trim() || `Draft ${new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}`;
    try {
      await api.post("/api/drafts", { label, customer_name: custName.trim(), customer_phone: custPhone.trim(), items });
      toast(`Draft saved: "${label}".`, "success");
      resetBill();
      void queryClient.invalidateQueries({ queryKey: ["drafts"] });
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }

  async function loadDraft(dr: DraftBill) {
    try {
      const raw = Array.isArray(dr.items) ? (dr.items as Record<string, unknown>[]) : [];
      setItems(
        raw.map((it) => {
          const prod = list.find((p) => p.id === it.product_id);
          return {
            product_id: Number(it.product_id),
            name: String(it.name || prod?.name || "?"),
            price: Number(it.price || prod?.selling_price || 0),
            gst_percent: Number(it.gst_percent || prod?.gst_percent || 0),
            tablets_per_strip: prod?.tablets_per_strip,
            qty: Number(it.qty || 1),
            stock: Number(prod?.stock_qty || 99),
            imei: String(it.imei || ""),
            barcode: String(it.barcode || ""),
          };
        }),
      );
      setCustName(dr.customer_name || "");
      setCustPhone(dr.customer_phone || "");
      await api.delete(`/api/drafts/${dr.id}`);
      void queryClient.invalidateQueries({ queryKey: ["drafts"] });
      setDraftsOpen(false);
      toast(`Draft "${dr.label}" loaded.`, "success");
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }

  async function deleteDraft(id: number) {
    try {
      await api.delete(`/api/drafts/${id}`);
      toast("Draft deleted.", "info");
      void queryClient.invalidateQueries({ queryKey: ["drafts"] });
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }

  // ── repeat a bill ──────────────────────────────────────────────────
  async function repeatBill(saleId: number | null) {
    if (!saleId) return toast("No previous bill to repeat.", "warning");
    try {
      const d = await api.get<InvoiceData>(`/api/sales/${saleId}`);
      const next: BillItem[] = [];
      for (const it of d.items) {
        const prod = list.find((p) => p.id === it.product_id);
        if (!prod || prod.stock_qty < it.quantity) {
          toast(`Skipping ${it.product_name} (insufficient stock).`, "warning");
          continue;
        }
        const ex = next.find((n) => n.product_id === prod.id);
        if (ex) ex.qty += it.quantity;
        else next.push(newItem(prod, it.quantity));
      }
      resetBill();
      setItems(next);
      setCustName(d.sale.customer_name || "");
      setCustPhone(d.sale.customer_phone || "");
      setDocName(d.sale.doctor_name || "");
      setDocReg(d.sale.doctor_reg_no || "");
      setGst(String(d.sale.gst_percent || 0));
      setDiscountType(d.sale.discount_type || "amount");
      setDiscount(String(d.sale.discount_value || 0));
      toast("Bill repeated — review and generate.", "success");
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }

  // "Edit" from History -> Sales arrives as navigation state.
  useEffect(() => {
    const id = (location.state as { editSaleId?: number } | null)?.editSaleId;
    if (id && products.data) {
      navigate(location.pathname, { replace: true, state: null });
      void loadForEdit(id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state, products.data]);

  // "Repeat" from the Sales / Ledger invoice arrives as navigation state.
  useEffect(() => {
    const id = (location.state as { repeatSaleId?: number } | null)?.repeatSaleId;
    if (id && products.data) {
      navigate(location.pathname, { replace: true, state: null });
      void repeatBill(id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state, products.data]);

  const tiles = list.filter((p) => {
    const f = tileFilter.trim().toLowerCase();
    return !f || p.name.toLowerCase().includes(f) || (p.brand || "").toLowerCase().includes(f) || (p.shelf_location || "").toLowerCase().includes(f);
  });

  return (
    <>
      <div className="row g-3">
        <div className="col-12 col-lg-8">
          <div className="card-s p-3 mb-3">
            <div className="d-flex justify-content-between align-items-center mb-3 flex-wrap gap-2">
              <div>
                <h6 className="fw-bold mb-0">{editId ? "Edit Bill" : "New Bill"}</h6>
                <span className="badge bg-secondary">{editId ? editInvoice : invoiceNo.data?.invoice_no ?? "INV-…"}</span>
              </div>
              <div className="d-flex gap-2 flex-wrap">
                {can("reports.daily") && (
                  <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => navigate("/reports", { state: { rep: "cash-closing" } })}>
                    Cash Closing
                  </button>
                )}
                {!editId && (
                  <>
                <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => void hold()}>
                  Hold
                </button>
                <button type="button" className="btn btn-sm btn-outline-purple" style={{ color: "#7c3aed", borderColor: "#7c3aed" }} onClick={() => setDraftsOpen(true)}>
                  Drafts{draftCount > 0 && <span className="draft-badge ms-1">{draftCount}</span>}
                </button>
                  </>
                )}
                <div className="form-check form-switch mb-0 d-flex align-items-center gap-1">
                  <input className="form-check-input" type="checkbox" id="tileMode" role="switch" checked={tile} onChange={(e) => setTile(e.target.checked)} />
                  <label className="form-check-label small fw-semibold" htmlFor="tileMode">
                    Tile Mode
                  </label>
                </div>
              </div>
            </div>

            <div className="row g-2 mb-3">
              <div className="col-6">
                <label className="form-label" htmlFor="custName">Customer Name</label>
                <TypeAhead<Customer>
                  id="custName"
                  className="form-control"
                  placeholder="Walk-in Customer"
                  items={customerList}
                  keysOf={(c) => [c.customer_name, c.customer_phone || ""]}
                  labelOf={(c) => c.customer_name}
                  hintOf={(c) => c.customer_phone || ""}
                  rowKey={(c) => `${c.id ?? "b"}|${c.customer_phone ?? ""}|${c.customer_name}`}
                  text={custName}
                  onText={setCustName}
                  onPick={(c) => {
                    setCustName(c.customer_name);
                    setCustPhone(c.customer_phone || "");
                  }}
                />
              </div>
              <div className="col-6">
                <label className="form-label" htmlFor="custPhone">Phone</label>
                <TypeAhead<Customer>
                  id="custPhone"
                  className="form-control"
                  placeholder="10-digit"
                  items={customerList.filter((c) => c.customer_phone)}
                  keysOf={(c) => [c.customer_phone || "", c.customer_name]}
                  labelOf={(c) => c.customer_phone || ""}
                  hintOf={(c) => c.customer_name}
                  rowKey={(c) => `${c.id ?? "b"}|${c.customer_phone ?? ""}|${c.customer_name}`}
                  text={custPhone}
                  onText={setCustPhone}
                  onPick={(c) => {
                    setCustPhone(c.customer_phone || "");
                    setCustName(c.customer_name);
                  }}
                />
              </div>
            </div>

            {canEmail && (
              <div className="mb-3">
                <label className="form-label" htmlFor="custEmail">Email <span className="text-muted small">(optional)</span></label>
                <input id="custEmail" type="email" className="form-control" placeholder="customer@example.com" value={custEmail} onChange={(e) => setCustEmail(e.target.value)} />
                {custEmail.trim() && !custPhone.trim() && <div className="form-text text-warning">Add the phone number too, so the email can be saved with the customer.</div>}
              </div>
            )}

            <div className="row g-2 mb-3">
              <div className="col-8">
                <label className="form-label" htmlFor="docName">Doctor</label>
                <TypeAhead<Doctor>
                  id="docName"
                  className="form-control"
                  placeholder="Optional"
                  items={doctorList}
                  keysOf={(d) => [d.name, d.registration_no || ""]}
                  labelOf={(d) => d.name}
                  hintOf={(d) => d.registration_no || ""}
                  rowKey={(d) => d.id}
                  text={docName}
                  onText={setDocName}
                  onPick={(d) => {
                    setDocName(d.name);
                    setDocReg(d.registration_no || "");
                  }}
                />
              </div>
              <div className="col-4">
                <label className="form-label" htmlFor="docReg">Reg. No.</label>
                <input className="form-control" id="docReg" placeholder="Optional" value={docReg} onChange={(e) => setDocReg(e.target.value)} />
              </div>
            </div>

            <div className="mb-3">
              <label className="form-label" htmlFor="billBarcodeInput">Barcode Scanner</label>
              <div className="d-flex gap-2 align-items-start">
                <input className="form-control" id="billBarcodeInput" placeholder="Scan or type barcode — auto adds to bill" value={barcode} onChange={(e) => setBarcode(e.target.value)} />
                <button
                  type="button"
                  className={`btn btn-sm ${scannerBridge.deviceConnected ? "btn-success" : "btn-outline-primary"} text-nowrap`}
                  onClick={() => setScannerModalOpen(true)}
                  title="Pair smartphone as wireless/USB barcode scanner"
                >
                  {scannerBridge.deviceConnected ? `📱 ${scannerBridge.deviceName || "Paired"}` : "📱 Connect Mobile Scanner"}
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-outline-secondary text-nowrap"
                  onClick={() => setCameraModalOpen(true)}
                  title="Scan directly with this device camera (Direct Mobile Billing)"
                >
                  📷 Camera
                </button>
                <button type="button" className="btn-mic" disabled style={{ opacity: 0.4 }} title="Voice entry is deferred (tracker)">
                  🎤
                </button>
              </div>
            </div>

            {!tile ? (
              <div className="row g-2 align-items-end mb-2">
                <div className="col-12 col-md-6">
                  <label className="form-label">Product</label>
                  <ProductAutocomplete products={list} text={searchText} onText={setSearchText} onPick={setPicked} />
                </div>
                <div className="col-5 col-md-2">
                  <label className="form-label">Price ₹</label>
                  <input type="number" className="form-control" readOnly value={picked ? (picked.selling_price ?? 0) : ""} />
                </div>
                <div className="col-4 col-md-2">
                  <label className="form-label">Qty</label>
                  <input type="number" className="form-control" min={1} value={addQty} onChange={(e) => setAddQty(e.target.value)} />
                </div>
                <div className="col-3 col-md-1">
                  <span className="badge bg-light text-dark border d-block py-2 text-center" style={{ fontSize: ".72rem" }}>
                    Stock:{picked ? picked.stock_qty : "-"}
                  </span>
                </div>
                <div className="col-12 col-md-1">
                  <button type="button" className="btn btn-brand w-100" onClick={addSelected}>
                    +
                  </button>
                </div>
              </div>
            ) : (
              <div>
                <input className="form-control form-control-sm mb-2" placeholder="Filter tiles…" value={tileFilter} onChange={(e) => setTileFilter(e.target.value)} />
                <div className="row g-2">
                  {tiles.map((p) => {
                    const out = p.stock_qty <= 0;
                    return (
                      <div key={p.id} className="col-6 col-sm-4 col-md-3">
                        <div className={`product-tile${out ? " out" : ""}`} onClick={out ? undefined : () => addToBill(p, 1)}>
                          <div className="tile-name">{p.name}</div>
                          {p.shelf_location && <div className="small text-muted">{p.shelf_location}</div>}
                          <div className="tile-price">{fc(p.selling_price)}</div>
                          <div className="tile-stock">
                            <span className={`badge ${p.stock_qty > 0 ? "badge-ok" : "badge-low"}`}>{formatMedicineQuantity(p.stock_qty, p.tablets_per_strip)}</span>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            <hr className="my-2" />
            {items.map((it, idx) => (
              <div key={it.product_id} className={`bi-row${it.tablets_per_strip ? " bi-row-strip" : ""}`}>
                <div>
                  <div className="fw-semibold" style={{ fontSize: ".9rem" }}>{it.name}</div>
                  <small className="text-muted">
                    {fc(it.price)} each{it.gst_percent ? ` · GST ${it.gst_percent}%` : ""}
                  </small>
                </div>
                {it.tablets_per_strip ? <StripQuantity item={it} size={it.tablets_per_strip} onChange={(qty) => setQty(idx, String(qty))} /> : <input
                  type="number"
                  className="form-control form-control-sm"
                  min={1}
                  max={it.stock}
                  value={it.qty}
                  onChange={(e) => setQty(idx, e.target.value)}
                  style={{ padding: "3px 6px" }}
                />}
                <div className="text-end fw-semibold">{fc(it.price * it.qty)}</div>
                <div />
                <button type="button" className="btn btn-sm text-danger border-0 p-0" aria-label="Remove" onClick={() => setItems(items.filter((_, i) => i !== idx))}>
                  ✕
                </button>
              </div>
            ))}
            {items.length === 0 && <div className="text-muted text-center py-3 small">No items added yet.</div>}
          </div>
        </div>

        <div className="col-12 col-lg-4">
          <div className="card-s p-3 mb-3">
            <h6 className="fw-bold mb-3">Bill Summary</h6>
            <div className="mb-2">
              <label className="form-label" htmlFor="billDiscount">Discount</label>
              <div className="input-group">
                <input type="number" className="form-control" id="billDiscount" min={0} value={discount} onChange={(e) => setDiscount(e.target.value)} />
                <select className="form-select" style={{ maxWidth: 110 }} value={discountType} onChange={(e) => setDiscountType(e.target.value)}>
                  <option value="amount">₹ Amount</option>
                  <option value="percent">% Percent</option>
                </select>
              </div>
              {discountType === "percent" && subtotal > 0 && <small className="text-success">= {fc(discountAmt)} off</small>}
            </div>
            {!itemGst && <div className="mb-2">
              <label className="form-label" htmlFor="billGst">GST %</label>
              <input type="number" className="form-control" id="billGst" min={0} value={gst} onChange={(e) => setGst(e.target.value)} />
            </div>}
            <div className="mb-2">
              <label className="form-label" htmlFor="billPaymentMode">Payment Mode</label>
              <select
                className="form-select"
                id="billPaymentMode"
                value={payMode}
                onChange={(e) => {
                  setPayMode(e.target.value);
                  if (e.target.value === "Split" && splits.length === 0) setSplits([{ key: splitKey.current++, mode: "Cash", amount: "" }]);
                }}
              >
                <option value="Cash">Cash</option>
                <option value="UPI">UPI</option>
                <option value="Card">Card</option>
                <option value="Split">Split Payment</option>
                <option value="Due">Due / Credit</option>
              </select>
            </div>
            {payMode === "Split" && (
              <div className="mb-2">
                <label className="form-label">Split Amounts</label>
                {splits.map((r) => (
                  <div key={r.key} className="split-row">
                    <select className="form-select form-select-sm" value={r.mode} onChange={(e) => setSplits(splits.map((x) => (x.key === r.key ? { ...x, mode: e.target.value } : x)))}>
                      <option>Cash</option>
                      <option>UPI</option>
                      <option>Card</option>
                      <option>Bank Transfer</option>
                    </select>
                    <input type="number" className="form-control form-control-sm" placeholder="₹ Amount" value={r.amount} onChange={(e) => setSplits(splits.map((x) => (x.key === r.key ? { ...x, amount: e.target.value } : x)))} />
                    <button type="button" className="btn btn-sm text-danger border-0 p-0" aria-label="Remove" onClick={() => setSplits(splits.filter((x) => x.key !== r.key))}>
                      ✕
                    </button>
                  </div>
                ))}
                <button type="button" className="btn btn-sm btn-outline-secondary mt-1" onClick={() => setSplits([...splits, { key: splitKey.current++, mode: "Cash", amount: "" }])}>
                  + Add Payment
                </button>
                <div className="mt-1 small text-muted">
                  Remaining: <strong style={{ color: splitRemaining <= 0 ? "#16a34a" : "#dc2626" }}>{fc(splitRemaining)}</strong>
                </div>
              </div>
            )}
            {payMode === "Due" && (
              <div className="alert alert-warning p-2 small mb-2">
                Bill will be saved as <strong>unpaid</strong>. Collect payment from Ledger later.
              </div>
            )}
            <hr />
            <div className="d-flex justify-content-between"><span>Subtotal</span><strong>{fc(subtotal)}</strong></div>
            <div className="d-flex justify-content-between text-danger"><span>Discount</span><strong>-{fc(discountAmt)}</strong></div>
            {itemGst && [...itemRates.entries()].sort(([a], [b]) => a - b).map(([rate, tax]) => (
              <div key={rate} className="d-flex justify-content-between"><span>GST ({rate}%)</span><strong>+{fc(tax)}</strong></div>
            ))}
            {!itemGst && <div className="d-flex justify-content-between"><span>GST</span><strong>+{fc(gstAmt)}</strong></div>}
            <hr className="my-1" />
            <div className="d-flex justify-content-between fs-5"><span>Grand Total</span><strong className="text-primary">{fc(grand)}</strong></div>
            <div className="d-grid gap-2 mt-3">
              {editId ? (
                <>
                  <button type="button" className="btn btn-success py-2" disabled={busy} onClick={() => void saveEdit()}>
                    Save Changes
                  </button>
                  <button type="button" className="btn btn-outline-secondary btn-sm" disabled={busy} onClick={leaveEdit}>
                    Cancel (don't change the bill)
                  </button>
                </>
              ) : (
                <>
                  <button type="button" className="btn btn-success py-2" disabled={busy} onClick={() => void generate(true)}>
                    Generate Bill
                  </button>
                  <button type="button" className="btn btn-outline-success py-2" disabled={busy} onClick={() => void generate(false)}>
                    Save
                  </button>
                  <button type="button" className="btn btn-outline-secondary btn-sm" onClick={() => void repeatBill(lastSaleId)}>
                    Repeat Last Bill
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      </div>

      {draftsOpen && (
        <Modal title="Saved Drafts" onClose={() => setDraftsOpen(false)} footer={<button type="button" className="btn btn-secondary" onClick={() => setDraftsOpen(false)}>Close</button>}>
          <div className="modal-body">
            {(drafts.data?.drafts ?? []).length === 0 && <div className="text-muted text-center py-3">No drafts saved.</div>}
            {(drafts.data?.drafts ?? []).map((dr) => (
              <div key={dr.id} className="d-flex justify-content-between align-items-center border-bottom py-2 px-2">
                <div>
                  <div className="fw-semibold">{dr.label}</div>
                  <small className="text-muted">
                    {dr.customer_name || "Walk-in"} · {Array.isArray(dr.items) ? dr.items.length : 0} item(s)
                  </small>
                </div>
                <div className="d-flex gap-2">
                  <button type="button" className="btn btn-sm btn-brand" onClick={() => void loadDraft(dr)}>Load</button>
                  <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => void deleteDraft(dr.id)}>Delete</button>
                </div>
              </div>
            ))}
          </div>
        </Modal>
      )}
      {invoiceId !== null && (
        <InvoiceModal
          saleId={invoiceId}
          onClose={() => setInvoiceId(null)}
          onOpen={setInvoiceId}
          onRepeat={(id) => {
            setInvoiceId(null);
            void repeatBill(id);
          }}
        />
      )}
      {scannerModalOpen && (
        <ConnectScannerModal
          session={scannerBridge.session}
          wsConnected={scannerBridge.wsConnected}
          deviceConnected={scannerBridge.deviceConnected}
          deviceName={scannerBridge.deviceName}
          busy={scannerBridge.busy}
          onCreatePairing={scannerBridge.createPairing}
          onDisconnect={scannerBridge.disconnect}
          onClose={() => setScannerModalOpen(false)}
        />
      )}
      {cameraModalOpen && (
        <Modal
          title="Direct Mobile Camera Scanner"
          onClose={() => setCameraModalOpen(false)}
          footer={
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setCameraModalOpen(false)}>
              Done
            </button>
          }
        >
          <div className="modal-body">
            <BarcodeCameraScanner
              compact
              onDetect={(d) => void resolveDirectScan(d.rawValue, d.format)}
            />
          </div>
        </Modal>
      )}
      {unknownScan && (
        <UnknownBarcodeModal
          barcode={unknownScan.raw_code || ""}
          barcodeFormat={unknownScan.barcode_format}
          gtin={unknownScan.parsed?.gtin}
          batchNo={unknownScan.parsed?.batch_no}
          expiryDate={unknownScan.parsed?.expiry_date}
          allowMapping={unknownScan.allow_mapping}
          onMapped={(p) => addRef.current(p, 1)}
          onClose={() => setUnknownScan(null)}
        />
      )}
      {batchChoiceScan && batchChoiceScan.product && (
        <Modal
          title={`Select Batch — ${batchChoiceScan.product.name}`}
          onClose={() => setBatchChoiceScan(null)}
          footer={
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setBatchChoiceScan(null)}>
              Cancel
            </button>
          }
        >
          <div className="modal-body">
            <div className="list-group">
              {(batchChoiceScan.batches || []).map((b) => (
                <button
                  key={b.id}
                  type="button"
                  className="list-group-item list-group-item-action d-flex justify-content-between align-items-center"
                  onClick={() => {
                    const prod = batchChoiceScan.product!;
                    addRef.current(
                      {
                        id: prod.id,
                        name: prod.name,
                        brand: prod.brand ?? "",
                        category: "",
                        imei: "",
                        barcode: prod.barcode ?? "",
                        warranty_months: 0,
                        purchase_price: b.purchase_price ?? prod.purchase_price,
                        selling_price: b.mrp ?? prod.selling_price,
                        stock_qty: b.qty_remaining,
                        gst_percent: prod.gst_percent,
                        low_stock_threshold: 0,
                        supplier_id: null,
                        created_at: null,
                        hsn_code: prod.hsn_code ?? null,
                        pack_size: prod.pack_size ?? null,
                        tablets_per_strip: prod.tablets_per_strip,
                        shelf_location: prod.shelf_location,
                        mfg_code: null,
                      },
                      1,
                    );
                    setBatchChoiceScan(null);
                  }}
                >
                  <div>
                    <div className="fw-semibold">Batch: {b.batch_no}</div>
                    <small className="text-muted">Exp: {b.expiry_date || "N/A"} · Qty: {b.qty_remaining}</small>
                  </div>
                  <span className="fw-bold">{fc(b.mrp ?? batchChoiceScan.product!.selling_price)}</span>
                </button>
              ))}
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}
