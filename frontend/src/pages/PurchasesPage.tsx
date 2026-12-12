import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { todayStr } from "../lib/format";
import { useProductsAll, useSuppliersAll } from "../lib/queries";
import { useToastOnError } from "../lib/hooks";
import Field from "../ui/Field";
import ProductAutocomplete from "../ui/ProductAutocomplete";
import PurchaseBillForm from "./PurchaseBillForm";
import SupplierOrdersPane from "./SupplierOrdersPane";
import { useToast } from "../ui/Toast";

// Purchase history is NOT on this tab any more (2026-10-23): it lives in History -> Purchase history (date filter, payment status, Edit, Pay).
// The saved lines are still loaded here, only to warn about a duplicate supplier bill number in Bill Entry.
// Port of the legacy Purchases tab, manual form only (templates/client/index.html): markup L394-L439,
// JS loadPurchases L1900-L1923, save L1925-L1949. The legacy "Scan Invoice (OCR)" button (L401, Tesseract) is gone: scanning now
// lives inside Bill Entry as "Scan Bill (Gemini)" (2026-10-18, backend POST /api/purchases/scan). Bill Entry (PurchaseBillForm.tsx, 2026-10-17) is the default form and
// uses POST /api/purchases/bulk; the old single-item form stays behind the "Single item form" button (it writes an audit row, bulk does not - D23).
interface Purchase {
  id: number;
  product_id: number | null;
  product_name: string | null;
  quantity: number;
  purchase_cost: number | null;
  supplier_id: number | null;
  date: string | null;
  batch_no: string | null;
  expiry_date: string | null;
  free_qty?: number | null;
  discount_percent?: number | null;
  supplier_invoice_no?: string | null;
}

interface FormState {
  qty: string;
  cost: string;
  supplierId: string;
  batchNo: string;
  expiry: string;
  mrp: string;
  hsn: string;
  date: string;
  notes: string;
}
const blankForm = (): FormState => ({ qty: "1", cost: "0", supplierId: "", batchNo: "", expiry: "", mrp: "", hsn: "", date: todayStr(), notes: "" });

export default function PurchasesPage() {
  const { can } = useAuth();
  const location = useLocation();
  const toast = useToast();
  const queryClient = useQueryClient();

  const products = useProductsAll();
  const suppliers = useSuppliersAll();
  const purchases = useQuery({ queryKey: ["purchases", "list"], queryFn: () => api.get<{ purchases: Purchase[] }>("/api/purchases") });
  useToastOnError(products);
  useToastOnError(suppliers);
  useToastOnError(purchases);

  const [form, setForm] = useState<FormState>(blankForm);
  const [productText, setProductText] = useState("");
  const [productId, setProductId] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [mode, setMode] = useState<"bill" | "single">("bill");
  const [section, setSection] = useState<"purchases" | "orders">(
    location.state?.section === "orders" || !can("purchase.create") ? "orders" : "purchases",
  );

  const set = (k: keyof FormState) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));

  async function onSave() {
    const quantity = parseInt(form.qty) || 0;
    if (productId === null) {
      toast("Select a product.", "error");
      return;
    }
    if (quantity <= 0) {
      toast("Quantity must be > 0.", "error");
      return;
    }
    setSaving(true);
    try {
      await api.post("/api/purchases", {
        product_id: productId,
        quantity,
        purchase_cost: form.cost || 0,
        supplier_id: form.supplierId || null,
        date: form.date || todayStr(),
        notes: form.notes.trim(),
        batch_no: form.batchNo.trim(),
        expiry_date: form.expiry || null,
        mrp: form.mrp || null,
        hsn_code: form.hsn.trim(),
      });
      toast("Purchase saved & stock updated.");
      setForm(blankForm());
      setProductText("");
      setProductId(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["products"] }),
        queryClient.invalidateQueries({ queryKey: ["purchases"] }),
      ]);
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  }

  const rows = purchases.data?.purchases;

  return (
    <>
      <ul className="nav nav-pills mb-3">
        {can("purchase.create") && <li className="nav-item"><button type="button" className={`nav-link${section === "purchases" ? " active" : ""}`} onClick={() => setSection("purchases")}>Bill Entry</button></li>}
        {can("purchase.view") && <li className="nav-item"><button type="button" className={`nav-link${section === "orders" ? " active" : ""}`} onClick={() => setSection("orders")}>Supplier Orders</button></li>}
      </ul>
      {section === "orders" && can("purchase.view") ? <SupplierOrdersPane /> :
    <div className="row g-3">
      {can("purchase.create") && (
        <div className={mode === "bill" ? "col-12" : "col-12 col-lg-6"}>
          <div className="card-s p-3">
            <div className="d-flex justify-content-between align-items-center mb-3 flex-wrap gap-2">
              <h6 className="fw-bold mb-0">{mode === "bill" ? "Bill Entry (wholesaler bill, many items)" : "Add Purchase (single item)"}</h6>
              <div className="d-flex gap-2">
                <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => setMode(mode === "bill" ? "single" : "bill")}>
                  {mode === "bill" ? "Single item form" : "Bill Entry"}
                </button>
              </div>
            </div>
            {mode === "bill" ? (
              <PurchaseBillForm products={products.data?.products ?? []} suppliers={suppliers.data?.suppliers ?? []} purchases={rows ?? []} />
            ) : (
            <form onSubmit={(e) => e.preventDefault()}>
              <div className="mb-2">
                <label className="form-label">Product *</label>
                <ProductAutocomplete
                  products={products.data?.products ?? []}
                  text={productText}
                  onText={setProductText}
                  onPick={(p) => setProductId(p ? p.id : null)}
                />
              </div>
              <div className="mb-2">
                <label className="form-label" htmlFor="purchaseSupplierSelect">Supplier</label>
                <select id="purchaseSupplierSelect" className="form-select" value={form.supplierId} onChange={set("supplierId")}>
                  <option value="">-- No Supplier --</option>
                  {suppliers.data?.suppliers.map((s) => (
                    <option key={s.id} value={String(s.id)}>
                      {s.agency_name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="row g-2 mb-2">
                <Field id="purchaseQty" label="Qty *" wrap="col-6" type="number" min="1" value={form.qty} onChange={set("qty")} />
                <Field id="purchaseCost" label="Cost/unit ₹" wrap="col-6" type="number" min="0" step="0.01" value={form.cost} onChange={set("cost")} />
              </div>
              <div className="row g-2 mb-2">
                <Field id="purchaseBatchNo" label="Batch No" wrap="col-6" placeholder="Optional" value={form.batchNo} onChange={set("batchNo")} />
                <Field id="purchaseExpiryDate" label="Expiry Date" wrap="col-6" type="date" value={form.expiry} onChange={set("expiry")} />
              </div>
              <div className="row g-2 mb-2">
                <Field id="purchaseMrp" label="MRP ₹" wrap="col-6" type="number" min="0" step="0.01" placeholder="Optional" value={form.mrp} onChange={set("mrp")} />
                <Field id="purchaseHsn" label="HSN Code" wrap="col-6" placeholder="Optional" value={form.hsn} onChange={set("hsn")} />
              </div>
              <Field id="purchaseDate" label="Date" wrap="mb-2" type="date" value={form.date} onChange={set("date")} />
              <Field id="purchaseNotes" label="Notes" wrap="mb-3" placeholder="Optional" value={form.notes} onChange={set("notes")} />
              <button type="button" className="btn btn-brand w-100" onClick={onSave} disabled={saving}>
                Save &amp; Update Stock
              </button>
            </form>
            )}
          </div>
        </div>
      )}
    </div>}
    </>
  );
}
