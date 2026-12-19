import { useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../lib/api";
import { fetchScanModels, matchSupplier, normName, scanBillPhoto, type ScanBill, type ScanInfo } from "../lib/billScan";
import { fc, r2, todayStr } from "../lib/format";
import { FULL_PAY_MODES, type PurchaseBillRow } from "../lib/purchaseBills";
import { useManufacturersAll, type Manufacturer, type Product, type Supplier } from "../lib/queries";
import { useToast } from "../ui/Toast";
import TypeAhead from "../ui/TypeAhead";

// Remembered scan model / thinking choice (per browser; blank when storage is unavailable).
function readPref(k: string): string {
  try {
    return window.localStorage.getItem(k) ?? "";
  } catch {
    return "";
  }
}
function savePref(k: string, v: string) {
  try {
    window.localStorage.setItem(k, v);
  } catch {
    /* private mode: the choice just is not remembered */
  }
}

// Bill Entry: one screen = one wholesaler bill (many lines), saved with POST /api/purchases/bulk (existing endpoint:
// stock += qty + free, batch row per line, unknown item name = new product). Columns follow the printed bill:
// MRP | Item | Pack | Mfg | Batch | Exp | GST | Qty | Free | Rate | %Disc | Amount. HSN is NOT shown (the DB keeps it).
// Money rules (checked against 4 sample bills): line Amount = Qty x Rate (before discount); the %Disc is taken off at the
// bottom; GST is charged on the discounted amount. A bill-level "Cash Disc %" (printed by some wholesalers) is folded
// into every line's saved discount_percent.
// Config F-b: Item and Mfg are type-aheads (ui/TypeAhead.tsx: prefix match on name / barcode and on manufacturer code / name,
// fixed-position list). Picking a medicine fills the EMPTY pack / mfg / GST / rate cells (batch stays empty). Manufacturer codes
// are matched case-insensitively and SAVED upper-case (the manufacturers table keeps codes upper-case).
// Payment (2026-10-23, stockist ledger): same Payment Mode box as Billing - Cash / UPI / Card / Bank Transfer / Cheque (whole bill paid), Split
// Payment (amounts per mode, "Remaining" shown) or Due / Credit (nothing paid). Sent as payment_mode / payment_splits / bill_total; the server
// creates the bill header + payments, and Ledger -> Stockist adds them up. Editing a bill that already has a header shows its payments
// read-only (new payments go through Record Payment in Ledger / History); editing an OLD bill (no header) can start tracking it.
// Scan Bill (2026-10-18): a photo of the bill goes to POST /api/purchases/scan (Gemini, key stays on the server); the answer FILLS
// this same grid + header (nothing is saved). Rows the backend is unsure about get a red "warn" note until the row is edited.

interface Line {
  key: number;
  text: string;
  productId: number | null;
  hsn: string; // hidden: copied from a picked product, sent along, never displayed
  mrp: string;
  pack: string;
  mfg: string;
  batch: string;
  exp: string;
  gst: string;
  qty: string;
  quantityUnit?: "tablet" | "strip";
  free: string;
  rate: string;
  disc: string;
  warn: string; // "" or why the scan was unsure about this row (cleared when the row is edited)
}

/** A saved purchase row as GET /api/purchases returns it (History -> Purchases -> Edit refills the grid from these). */
export interface PurchaseRow {
  edit_token?: string;
  id: number;
  product_id: number | null;
  product_name: string | null;
  quantity: number;
  purchase_cost: number | null;
  supplier_id: number | null;
  date: string | null;
  batch_no: string | null;
  expiry_date: string | null;
  hsn_code?: string | null;
  pack_size?: string | null;
  mfg_code?: string | null;
  free_qty?: number | null;
  discount_percent?: number | null;
  gst_percent?: number | null;
  mrp?: number | null;
  supplier_invoice_no?: string | null;
  bill_id?: number | null;
}
export interface PurchaseEdit {
  ids: number[];
  supplierId: number | null;
  invoiceNo: string;
  date: string;
  rows: PurchaseRow[];
  bill?: PurchaseBillRow | null;   // the saved bill header (null / missing = an old bill without payment record)
}

interface SplitRow {
  key: number;
  mode: string;
  amount: string;
}

interface ExistingPurchase {
  supplier_id: number | null;
  supplier_invoice_no?: string | null;
}

const COLS = ["mrp", "item", "pack", "mfg", "batch", "exp", "gst", "qty", "free", "rate", "disc"] as const;
type Col = (typeof COLS)[number];

let nextKey = 1;
const blankLine = (): Line => ({
  key: nextKey++,
  text: "",
  productId: null,
  hsn: "",
  mrp: "",
  pack: "",
  mfg: "",
  batch: "",
  exp: "",
  gst: "",
  qty: "",
  free: "",
  rate: "",
  disc: "",
  warn: "",
});
const blankLines = (n: number): Line[] => Array.from({ length: n }, blankLine);

const num = (s: string): number => {
  const n = parseFloat(s);
  return Number.isFinite(n) ? n : 0;
};
const isBlankLine = (l: Line): boolean => !l.text.trim() && !l.qty.trim() && !l.rate.trim() && !l.batch.trim();
const expOk = (s: string): boolean => !s.trim() || /^(0?[1-9]|1[0-2])\/(\d{2}|\d{4})$/.test(s.trim()) || /^\d{4}-\d{2}-\d{2}$/.test(s.trim());

const WIDTH: Record<Col, number> = { mrp: 78, item: 230, pack: 74, mfg: 66, batch: 104, exp: 74, gst: 62, qty: 62, free: 58, rate: 84, disc: 66 };
const PLACEHOLDER: Partial<Record<Col, string>> = { exp: "MM/YY", gst: "%", disc: "%" };

export default function PurchaseBillForm({
  products,
  suppliers,
  purchases,
  edit,
  onDone,
}: {
  products: readonly Product[];
  suppliers: readonly Supplier[];
  purchases: readonly ExistingPurchase[];
  edit?: PurchaseEdit;   // set = editing a saved bill: grid pre-filled, Save sends PUT /api/purchases/bill
  onDone?: () => void;
}) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const mfgs = useManufacturersAll(); // a failed / slow list just means no suggestions - the Mfg cell is still free text

  const [supplierId, setSupplierId] = useState(edit?.supplierId ? String(edit.supplierId) : "");
  const [invoiceNo, setInvoiceNo] = useState(edit?.invoiceNo ?? "");
  const [date, setDate] = useState(edit?.date || todayStr());
  const [billDisc, setBillDisc] = useState("");
  const [printedTotal, setPrintedTotal] = useState("");
  const [lines, setLines] = useState<Line[]>(() =>
    edit
      ? [...edit.rows.map((r): Line => ({
          ...blankLine(), text: r.product_name || "", productId: r.product_id, hsn: r.hsn_code || "", mrp: r.mrp != null ? String(r.mrp) : "",
          pack: r.pack_size || "", mfg: r.mfg_code || "", batch: r.batch_no || "", exp: r.expiry_date || "", gst: r.gst_percent ? String(r.gst_percent) : "",
          qty: String(r.quantity ?? ""), free: r.free_qty ? String(r.free_qty) : "", rate: r.purchase_cost != null ? String(r.purchase_cost) : "",
          disc: r.discount_percent ? String(r.discount_percent) : "",
        })), blankLine(), blankLine()]
      : blankLines(6),
  );
  const hasHeader = !!edit?.bill;
  const [payMode, setPayMode] = useState<string>(edit && !hasHeader ? "" : "Cash");   // "" = do not track (old bill being edited)
  const [splits, setSplits] = useState<SplitRow[]>([]);
  const splitKey = useRef(1);
  const [saving, setSaving] = useState(false);
  const send = <T,>(path: string, body: Record<string, unknown>) => (edit ? api.put<T>(path, body) : api.post<T>(path, body));
  const [scanning, setScanning] = useState(false);
  const [scanNotes, setScanNotes] = useState<string[]>([]); // shown above the grid after a scan
  const [scanned, setScanned] = useState(false); // rows came from a scan -> saved with source "bill_scan_gemini"
  const photoInput = useRef<HTMLInputElement>(null);
  // Model test options (Scan Bill): "" = server default (cheapest safe path, falls back when the default model is busy).
  const modelsQ = useQuery({ queryKey: ["scan-models"], queryFn: fetchScanModels, staleTime: Infinity, retry: false });
  const [scanModel, setScanModel] = useState<string>(() => readPref("scanModel"));
  const [scanThinking, setScanThinking] = useState<string>(() => readPref("scanThinking"));
  const [scanInfo, setScanInfo] = useState<ScanInfo | null>(null);

  const byName = useMemo(() => {
    const m = new Map<string, Product>();
    for (const p of products) m.set(p.name.trim().toLowerCase(), p);
    return m;
  }, [products]);

  // Looser key for scanned names: case / spaces / punctuation ignored ("Meftal-Spas Tab" == "MEFTAL SPAS TAB").
  const byNorm = useMemo(() => {
    const m = new Map<string, Product>();
    for (const p of products) {
      const k = normName(p.name);
      if (k && !m.has(k)) m.set(k, p);
    }
    return m;
  }, [products]);

  function patch(key: number, changes: Partial<Line>) {
    setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...changes, warn: "" } : l)));
  }

  // Links a product to the row and pre-fills the EMPTY cells (hsn is hidden; batch is never filled).
  function fromProduct(l: Line, p: Product, text: string): Partial<Line> {
    return {
      text,
      productId: p.id,
      quantityUnit: l.productId === p.id && p.tablets_per_strip ? l.quantityUnit : undefined,
      hsn: p.hsn_code || "",
      pack: l.pack || p.pack_size || "",
      mfg: l.mfg || p.mfg_code || "",
      gst: l.gst || (p.gst_percent ? String(p.gst_percent) : ""),
      rate: l.rate || (p.purchase_price ? String(p.purchase_price) : ""),
    };
  }

  function onField(l: Line, col: Col, value: string) {
    if (col !== "item") {
      patch(l.key, { [col]: value } as Partial<Line>);
      return;
    }
    // Item name typed by hand: an exact (case-insensitive) match of an existing product links it too.
    const p = byName.get(value.trim().toLowerCase());
    if (!p) {
      patch(l.key, { text: value, productId: null, quantityUnit: undefined });
      return;
    }
    patch(l.key, fromProduct(l, p, value));
  }

  // ---- Scan Bill ----
  function applyScan(bill: ScanBill) {
    const notes: string[] = [];
    const sup = matchSupplier(bill.supplier_name, suppliers);
    setSupplierId(sup ? String(sup.id) : "");
    if (!sup) {
      notes.push(
        bill.supplier_name
          ? `Supplier "${bill.supplier_name}" tumhari list mein nahi mila — upar Supplier dropdown se chuno (ya Config → Stockists mein jodo).`
          : "Bill par supplier ka naam nahi padha gaya — Supplier khud chuno."
      );
    }
    setInvoiceNo(bill.invoice_no);
    if (bill.invoice_date) setDate(bill.invoice_date);
    else notes.push("Bill ki date nahi padhi gayi — Bill Date check karo.");
    setBillDisc(bill.cash_discount_percent);
    setPrintedTotal(bill.printed_total);

    const rows = bill.items.map((it): Line => {
      const base: Line = {
        ...blankLine(),
        text: it.item_name,
        mrp: it.mrp,
        pack: it.pack,
        mfg: it.mfg,
        batch: it.batch_no,
        exp: it.exp,
        gst: it.gst,
        qty: it.qty,
        free: it.free,
        rate: it.rate,
        disc: it.disc,
        warn: it.warn,
      };
      const p = byNorm.get(normName(it.item_name));
      return p ? { ...base, ...fromProduct(base, p, p.name) } : base; // existing medicine: linked, its name used
    });
    setLines([...rows, blankLine(), blankLine()]);
    setScanned(true);

    notes.push(...bill.warnings);
    const flagged = rows.filter((r) => r.warn).length;
    if (flagged) notes.push(`${flagged} row laal hai — bill se milakar theek karo (row badalte hi laal hat jaata hai).`);
    const fresh = rows.filter((r) => r.productId === null).length;
    if (fresh) notes.push(`${fresh} item tumhari medicine list mein nahi mile — save par naye product ban jaayenge (naam check karo).`);
    setScanNotes(notes);
  }

  async function onPickPhoto(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = ""; // the same photo can be picked again
    if (!file) return;
    if (lines.some((l) => !isBlankLine(l)) && !window.confirm("Scan ki rows daalne se abhi bhari hui rows hat jaayengi. Aage badhein?")) return;
    setScanning(true);
    try {
      setScanInfo(null);
      const { bill, info } = await scanBillPhoto(file, { model: scanModel, thinking: scanThinking });
      setScanInfo(info);
      applyScan(bill);
      toast(`Bill padh liya: ${bill.items.length} item. Har row bill se match karke check karo, phir Save.`);
    } catch (err) {
      toast(errorMessage(err), "error"); // nothing was changed in the grid
    } finally {
      setScanning(false);
    }
  }

  function focusCell(row: number, col: Col) {
    window.setTimeout(() => document.querySelector<HTMLInputElement>(`[data-cell="${row}-${col}"]`)?.focus(), 0);
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>, row: number, col: Col) {
    if (e.key !== "Enter") return;
    e.preventDefault();
    if (row === lines.length - 1) setLines((ls) => [...ls, blankLine()]);
    focusCell(row + 1, col); // Enter = same column, next row
  }

  // ---- totals (same order as the printed bill) ----
  const billDiscPct = Math.min(Math.max(num(billDisc), 0), 100);
  const calc = useMemo(() => {
    let items = 0;
    let lineDisc = 0;
    let cashDisc = 0;
    let taxable = 0;
    let gst = 0;
    let qty = 0;
    let free = 0;
    let count = 0;
    for (const l of lines) {
      if (isBlankLine(l)) continue;
      const gross = num(l.qty) * num(l.rate);
      const afterLine = gross * (1 - Math.min(Math.max(num(l.disc), 0), 100) / 100);
      const afterAll = afterLine * (1 - billDiscPct / 100);
      items += gross;
      lineDisc += gross - afterLine;
      cashDisc += afterLine - afterAll;
      taxable += afterAll;
      gst += (afterAll * num(l.gst)) / 100;
      qty += num(l.qty);
      free += num(l.free);
      count += 1;
    }
    const net = taxable + gst;
    return { items, lineDisc, cashDisc, taxable, gst, net, rounded: Math.round(net), count, qty, free };
  }, [lines, billDiscPct]);

  const splitSum = r2(splits.reduce((sum, r) => sum + num(r.amount), 0));
  const payable = calc.rounded;
  const paidNow = hasHeader ? edit!.bill!.amount_paid : payMode === "" || payMode === "Due" ? 0 : payMode === "Split" ? splitSum : payable;
  const balance = Math.max(r2(payable - paidNow), 0);
  const printed = num(printedTotal);
  const diff = printed ? r2(calc.rounded - printed) : 0;

  async function onSave() {
    const used = lines.map((l, i) => ({ l, n: i + 1 })).filter(({ l }) => !isBlankLine(l));
    if (used.length === 0) {
      toast("Koi item nahi bhara.", "error");
      return;
    }
    for (const { l, n } of used) {
      if (!l.text.trim()) return void toast(`Row ${n}: item ka naam daalo.`, "error");
      if (num(l.qty) <= 0 || !Number.isInteger(num(l.qty))) return void toast(`Row ${n}: Qty poora number > 0 hona chahiye.`, "error");
      if (num(l.rate) < 0) return void toast(`Row ${n}: Rate negative nahi ho sakta.`, "error");
      if (num(l.free) < 0 || !Number.isInteger(num(l.free))) return void toast(`Row ${n}: Free poora number hona chahiye.`, "error");
      if (!expOk(l.exp)) return void toast(`Row ${n}: Exp aise likho: 12/28 (MM/YY).`, "error");
    }
    const inv = invoiceNo.trim();
    if (!edit && inv && purchases.some((p) => (p.supplier_invoice_no || "").toLowerCase() === inv.toLowerCase() && String(p.supplier_id ?? "") === supplierId)) {
      if (!window.confirm(`Invoice "${inv}" is supplier ke saath pehle se save hai. Phir bhi save karein?`)) return;
    }
    if (printed && Math.abs(diff) > 1 && !window.confirm(`Bill ka total ${fc(printed)} hai par yahan ${fc(calc.rounded)} aaya (fark ${fc(Math.abs(diff))}). Phir bhi save karein?`)) return;

    let paySplits: { mode: string; amount: number }[] = [];
    if (!hasHeader && payMode === "Split") {
      paySplits = splits.map((r) => ({ mode: r.mode, amount: num(r.amount) })).filter((r) => r.amount > 0);
      if (!paySplits.length) return void toast("Split payment ka kam se kam ek amount daalo.", "error");
      if (splitSum > payable + 0.01) return void toast(`Split amount (${fc(splitSum)}) bill total (${fc(payable)}) se zyada hai.`, "error");
    }
    if (!hasHeader && payMode !== "" && !supplierId && (payMode === "Due" || (payMode === "Split" && splitSum < payable - 0.005))) {
      return void toast("Due / adhoora payment ke liye Supplier (stockist) chuno, tabhi ledger mein dikhega.", "error");
    }
    if (hasHeader && balance > 0 && !supplierId) return void toast("Is bill ka paisa baaki hai — Supplier (stockist) chuno.", "error");

    setSaving(true);
    try {
      const res = await send<{ message?: string; new_products?: number }>(edit ? "/api/purchases/bill" : "/api/purchases/bulk", {
        ...(edit ? { ids: edit.ids, edit_tokens: Object.fromEntries(edit.rows.map((row) => [String(row.id), row.edit_token])) } : {}),
        supplier_id: supplierId || null,
        date: date || todayStr(),
        invoice_no: inv,
        source: scanned ? "bill_scan_gemini" : "bill_entry",
        ...(!hasHeader && payMode !== "" ? { payment_mode: payMode, payment_splits: paySplits, bill_total: payable } : { bill_total: payable }),
        items: used.map(({ l }) => {
          const eff = 100 - ((100 - Math.min(Math.max(num(l.disc), 0), 100)) * (100 - billDiscPct)) / 100;
          const stripSize = l.quantityUnit === "strip" ? products.find((product) => product.id === l.productId)?.tablets_per_strip ?? 1 : 1;
          return {
            product_id: l.productId,
            name: l.text.trim(),
            quantity: Math.round(num(l.qty)) * stripSize,
            free_qty: Math.round(num(l.free)) * stripSize,
            purchase_cost: num(l.rate) / stripSize,
            discount_percent: r2(eff),
            gst_percent: num(l.gst),
            mrp: l.mrp.trim() ? num(l.mrp) / stripSize : null,
            batch_no: l.batch.trim(),
            expiry_date: l.exp.trim(),
            pack_size: l.pack.trim(),
            mfg_code: l.mfg.trim().toUpperCase(),
            hsn_code: l.hsn,
          };
        }),
      });
      toast(res.message || "Bill saved & stock updated.");
      if (res.new_products) toast(`${res.new_products} naya product ban gaya (selling price Products mein set karo).`);
      if (edit) {
        await Promise.all([queryClient.invalidateQueries({ queryKey: ["products"] }), queryClient.invalidateQueries({ queryKey: ["purchases"] }), queryClient.invalidateQueries({ queryKey: ["purchase-bills"] })]);
        onDone?.();
        return;
      }
      setInvoiceNo("");
      setPayMode("Cash");
      setSplits([]);
      setBillDisc("");
      setPrintedTotal("");
      setLines(blankLines(6));
      setScanNotes([]);
      setScanned(false);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["products"] }),
        queryClient.invalidateQueries({ queryKey: ["purchases"] }),
        queryClient.invalidateQueries({ queryKey: ["purchase-bills"] }),
      ]);
    } catch (err) {
      toast(errorMessage(err), "error"); // all-or-nothing: on an error nothing was saved, the rows stay as typed
    } finally {
      setSaving(false);
    }
  }

  const cell = { fontSize: ".85rem", padding: "2px 4px" } as const;
  const head = { fontSize: ".75rem", whiteSpace: "nowrap" } as const;

  return (
    <div>
      <div className="d-flex flex-wrap align-items-center gap-2 mb-3">
        <input ref={photoInput} type="file" accept="image/*,application/pdf,.pdf" hidden onChange={onPickPhoto} />
        <button type="button" className="btn btn-sm" style={{ color: "#7c3aed", borderColor: "#7c3aed" }} onClick={() => photoInput.current?.click()} disabled={scanning || saving}>
          {scanning ? "Bill padh raha hai… (10-30 sec)" : "Scan Bill (Photo / PDF)"}
        </button>
        {modelsQ.data && (
          <>
            <select
              className="form-select form-select-sm w-auto"
              aria-label="Scan model"
              title="Model chuno (test ke liye). Khaali = default + busy hone par fallback."
              value={scanModel}
              onChange={(e) => { setScanModel(e.target.value); savePref("scanModel", e.target.value); }}
              disabled={scanning}
            >
              <option value="">Default: {modelsQ.data.default}</option>
              {modelsQ.data.models.filter((m) => m.id !== modelsQ.data.default).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}{m.price_in != null && m.price_out != null ? ` — $${m.price_in}/$${m.price_out} per 1M` : ""}
                </option>
              ))}
            </select>
            <select
              className="form-select form-select-sm w-auto"
              aria-label="Thinking"
              title="Thinking ke tokens bhi paise lete hain. minimal = sabse sasta, default = model khud tay kare."
              value={scanThinking}
              onChange={(e) => { setScanThinking(e.target.value); savePref("scanThinking", e.target.value); }}
              disabled={scanning}
            >
              <option value="">Thinking: default ({modelsQ.data.thinking_default})</option>
              {modelsQ.data.thinking.map((t) => (
                <option key={t} value={t}>Thinking: {t}</option>
              ))}
            </select>
          </>
        )}
        <span className="text-muted small">Bill ki saaf photo chuno / kheencho — neeche ke fields apne aap bhar jaayenge. Save se pehle sab check karo.</span>
      </div>
      {scanInfo && (
        <div className="small text-muted mb-2" data-testid="scan-info">
          Model: <strong>{scanInfo.model}</strong>
          {scanInfo.fallback_used ? " (default busy tha, fallback chala)" : ""} · thinking {scanInfo.thinking} · {scanInfo.seconds}s ·{" "}
          tokens in {scanInfo.usage.in ?? 0} / out {scanInfo.usage.out ?? 0} / thinking {scanInfo.usage.thinking ?? 0}
          {scanInfo.cost_usd != null ? ` · ≈ $${scanInfo.cost_usd} (~₹${(scanInfo.cost_usd * 90).toFixed(2)})` : ""}
        </div>
      )}
      {scanNotes.length > 0 && (
        <div className="alert alert-warning py-2 small mb-3 d-flex justify-content-between align-items-start gap-2" role="alert">
          <ul className="mb-0 ps-3">
            {scanNotes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
          <button type="button" className="btn-close" aria-label="Band karo" onClick={() => setScanNotes([])} />
        </div>
      )}
      <div className="row g-2 mb-3">
        <div className="col-12 col-md-4">
          <label className="form-label" htmlFor="billSupplier">Supplier</label>
          <select id="billSupplier" className="form-select" value={supplierId} onChange={(e) => setSupplierId(e.target.value)}>
            <option value="">-- No Supplier --</option>
            {suppliers.map((s) => (
              <option key={s.id} value={String(s.id)}>
                {s.agency_name}
              </option>
            ))}
          </select>
        </div>
        <div className="col-6 col-md-2">
          <label className="form-label" htmlFor="billInvNo">Bill / Inv No</label>
          <input id="billInvNo" className="form-control" placeholder="e.g. H2893" value={invoiceNo} onChange={(e) => setInvoiceNo(e.target.value)} />
        </div>
        <div className="col-6 col-md-2">
          <label className="form-label" htmlFor="billDate">Bill Date</label>
          <input id="billDate" type="date" className="form-control" value={date} onChange={(e) => setDate(e.target.value)} />
        </div>
        <div className="col-6 col-md-2">
          <label className="form-label" htmlFor="billCashDisc" title="Sirf agar bill ke neeche 'Less Cash Disc' hai">Cash Disc % (bill)</label>
          <input id="billCashDisc" type="number" min="0" max="100" step="0.01" className="form-control" placeholder="optional" value={billDisc} onChange={(e) => setBillDisc(e.target.value)} />
        </div>
        <div className="col-6 col-md-2">
          <label className="form-label" htmlFor="billPrinted" title="Bill par chhapa Net Payable — match check ke liye, save nahi hota">Bill Total ₹ (check)</label>
          <input id="billPrinted" type="number" min="0" step="0.01" className="form-control" placeholder="optional" value={printedTotal} onChange={(e) => setPrintedTotal(e.target.value)} />
        </div>
      </div>

      <div style={{ overflowX: "auto" }}>
        <table className="table table-sm align-middle mb-2" style={{ minWidth: 1130 }}>
          <thead>
            <tr style={head}>
              <th style={{ width: 28 }}>#</th>
              <th>MRP</th>
              <th>Item Description</th>
              <th>Pack</th>
              <th>Mfg</th>
              <th>Batch</th>
              <th>Exp</th>
              <th>GST%</th>
              <th>Qty</th>
              <th>Free</th>
              <th>Rate</th>
              <th>%Disc</th>
              <th className="text-end">Amount</th>
              <th style={{ width: 28 }} />
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => {
              const isNew = !!l.text.trim() && l.productId === null;
              return (
                <tr key={l.key} className={l.warn ? "table-warning" : undefined}>
                  <td style={cell} className="text-muted">{i + 1}</td>
                  {COLS.map((col) => {
                    const value = col === "item" ? l.text : (l[col] as string);
                    const numeric = col !== "item" && col !== "pack" && col !== "mfg" && col !== "batch" && col !== "exp";
                    const box = { width: WIDTH[col], minWidth: WIDTH[col] };
                    if (col === "item") {
                  return (
                        <td key={col} style={cell}>
                          <TypeAhead<Product>
                            className="form-control form-control-sm"
                            style={box}
                            dataCell={`${i}-${col}`}
                            items={products}
                            keysOf={(p) => [p.name, p.barcode || ""]}
                            labelOf={(p) => p.name}
                            hintOf={(p) => [p.pack_size, p.mfg_code].filter(Boolean).join(" · ")}
                            rowKey={(p) => p.id}
                            text={l.text}
                            onText={(t) => onField(l, "item", t)}
                            onPick={(p) => patch(l.key, fromProduct(l, p, p.name))}
                            onKeyDown={(e) => onKeyDown(e, i, col)}
                          />
                          {isNew && <small className="text-success">naya product banega</small>}
                          {l.warn && <div className="text-danger" style={{ fontSize: ".72rem", maxWidth: WIDTH.item }}>{l.warn}</div>}
                        </td>
                      );
                    }
                    if (col === "mfg") {
                      return (
                        <td key={col} style={cell}>
                          <TypeAhead<Manufacturer>
                            className="form-control form-control-sm"
                            style={box}
                            dataCell={`${i}-${col}`}
                            items={mfgs.data?.manufacturers ?? []}
                            keysOf={(m) => [m.code, m.name]}
                            labelOf={(m) => m.code}
                            hintOf={(m) => m.name}
                            rowKey={(m) => m.id}
                            text={l.mfg}
                            onText={(t) => patch(l.key, { mfg: t })}
                            onPick={(m) => patch(l.key, { mfg: m.code })}
                            onKeyDown={(e) => onKeyDown(e, i, col)}
                          />
                        </td>
                      );
                    }
                    return (
                      <td key={col} style={cell}>
                        <input
                          className="form-control form-control-sm"
                          style={box}
                          data-cell={`${i}-${col}`}
                          type={numeric ? "number" : "text"}
                          min={numeric ? "0" : undefined}
                          step={numeric ? (col === "qty" || col === "free" ? "1" : "0.01") : undefined}
                          placeholder={PLACEHOLDER[col]}
                          autoComplete="off"
                          value={value}
                          onChange={(e) => onField(l, col, e.target.value)}
                          onKeyDown={(e) => onKeyDown(e, i, col)}
                        />
                        {col === "qty" && !!products.find((p) => p.id === l.productId)?.tablets_per_strip && (
                          <select className="form-select form-select-sm mt-1" aria-label={`Unit for row ${i + 1}`} value={l.quantityUnit ?? "tablet"}
                            onChange={(e) => patch(l.key, { quantityUnit: e.target.value as Line["quantityUnit"] })}>
                            <option value="tablet">Tablets</option><option value="strip">Strips</option>
                          </select>
                        )}
                        {col === "rate" && !!products.find((p) => p.id === l.productId)?.tablets_per_strip && (
                          <span className="small text-muted">Per {l.quantityUnit === "strip" ? "strip" : "tablet"}</span>
                        )}
                      </td>
                    );
                  })}
                  <td className="text-end fw-semibold" style={cell}>
                    {num(l.qty) && num(l.rate) ? fc(num(l.qty) * num(l.rate)) : ""}
                  </td>
                  <td style={cell}>
                    <button type="button" className="btn btn-sm btn-link text-danger p-0" title="Row hatao" onClick={() => setLines((ls) => (ls.length > 1 ? ls.filter((x) => x.key !== l.key) : blankLines(1)))}>
                      ✕
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="d-flex flex-wrap gap-3 justify-content-between align-items-start">
        <div>
          <button type="button" className="btn btn-outline-secondary btn-sm me-2" onClick={() => setLines((ls) => [...ls, blankLine()])}>
            + Row
          </button>
          <button type="button" className="btn btn-outline-secondary btn-sm" onClick={() => { setLines(blankLines(6)); setScanNotes([]); setScanned(false); }} disabled={saving}>
            Clear
          </button>
          <div className="text-muted small mt-2">
            Enter = neeche wali row ka wahi column. Exp: 12/28. Item / Mfg: likhte hi list aati hai (shuruaat ke akshar se), ↑ ↓ + Enter se chuno; medicine chunte hi pack / mfg / GST / rate bhar jaate hain. List se na chuno to naya product banta hai.
            <br />
            Qty ya Free hi stock mein judta hai (Qty + Free). Rate = bill ka rate; %Disc neeche se ghatta hai, GST discount ke baad lagta hai.
          </div>
        </div>
        <table className="table table-sm mb-0" style={{ maxWidth: 330 }}>
          <tbody>
            <tr><td>Items / Qty / Free</td><td className="text-end">{calc.count} / {calc.qty} / {calc.free}</td></tr>
            <tr><td>Total</td><td className="text-end">{fc(calc.items)}</td></tr>
            <tr><td>Less Discount</td><td className="text-end">{fc(calc.lineDisc + calc.cashDisc)}</td></tr>
            <tr><td>Taxable</td><td className="text-end">{fc(calc.taxable)}</td></tr>
            <tr><td>GST</td><td className="text-end">{fc(calc.gst)}</td></tr>
            <tr className="fw-bold"><td>Net Payable (rounded)</td><td className="text-end">{fc(calc.rounded)}</td></tr>
            <tr><td>Paid</td><td className="text-end">{fc(paidNow)}</td></tr>
            <tr className="fw-bold"><td>Balance (baki)</td><td className={`text-end ${balance > 0 ? "balance-due" : "balance-clear"}`}>{balance > 0 ? fc(balance) : "—"}</td></tr>
            {printed > 0 && (
              <tr className={Math.abs(diff) <= 1 ? "text-success" : "text-danger"}>
                <td>Bill se match</td>
                <td className="text-end">{Math.abs(diff) <= 1 ? "✓ match" : `fark ${fc(Math.abs(diff))}`}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="border rounded p-2 mt-3" style={{ maxWidth: 520 }}>
        {hasHeader ? (
          <div className="small">
            <strong>Payment</strong>: {edit!.bill!.payment_mode} · paid {fc(edit!.bill!.amount_paid)} · status {edit!.bill!.status}.
            <div className="text-muted">Naya payment Ledger → Stockist (ya History → Pay) se record karo. Total badalne par balance apne aap badal jaata hai.</div>
          </div>
        ) : (
          <>
            <label className="form-label mb-1" htmlFor="billPayMode">Payment Mode</label>
            <select
              id="billPayMode"
              className="form-select"
              value={payMode}
              onChange={(e) => {
                setPayMode(e.target.value);
                if (e.target.value === "Split" && splits.length === 0) setSplits([{ key: splitKey.current++, mode: "Cash", amount: "" }]);
              }}
            >
              {edit && <option value="">Payment track mat karo (purana bill)</option>}
              {FULL_PAY_MODES.map((m) => <option key={m} value={m}>{m}</option>)}
              <option value="Split">Split Payment</option>
              <option value="Due">Due / Credit</option>
            </select>
            {payMode === "Split" && (
              <div className="mt-2">
                <label className="form-label">Split Amounts</label>
                {splits.map((r) => (
                  <div key={r.key} className="split-row">
                    <select className="form-select form-select-sm" value={r.mode} onChange={(e) => setSplits(splits.map((x) => (x.key === r.key ? { ...x, mode: e.target.value } : x)))}>
                      {FULL_PAY_MODES.map((m) => <option key={m}>{m}</option>)}
                    </select>
                    <input type="number" min="0" step="0.01" className="form-control form-control-sm" placeholder="₹ Amount" value={r.amount} onChange={(e) => setSplits(splits.map((x) => (x.key === r.key ? { ...x, amount: e.target.value } : x)))} />
                    <button type="button" className="btn btn-sm text-danger border-0 p-0" aria-label="Remove" onClick={() => setSplits(splits.filter((x) => x.key !== r.key))}>✕</button>
                  </div>
                ))}
                <button type="button" className="btn btn-sm btn-outline-secondary mt-1" onClick={() => setSplits([...splits, { key: splitKey.current++, mode: "Cash", amount: "" }])}>+ Add Payment</button>
                <div className="mt-1 small text-muted">
                  Remaining: <strong style={{ color: payable - splitSum <= 0.005 ? "#16a34a" : "#dc2626" }}>{fc(Math.max(r2(payable - splitSum), 0))}</strong>
                </div>
              </div>
            )}
            {payMode === "Due" && <div className="alert alert-warning p-2 small mt-2 mb-0">Bill <strong>unpaid</strong> save hoga. Paisa dene par Ledger → Stockist se payment record karo.</div>}
          </>
        )}
      </div>

      <button type="button" className="btn btn-brand w-100 mt-3" onClick={onSave} disabled={saving}>
        {edit ? "Save Changes" : "Save Bill & Update Stock"}
      </button>
    </div>
  );
}
