import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fc, r2 } from "../lib/format";
import { formatMedicineQuantity } from "../lib/sales";
import { useToastOnError } from "../lib/hooks";
import { useManufacturersAll, useProductsAll, type Manufacturer, type Product } from "../lib/queries";
import ConfirmDeleteModal from "../ui/ConfirmDeleteModal";
import Field from "../ui/Field";
import CategoryPicker from "../ui/CategoryPicker";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";
import TypeAhead from "../ui/TypeAhead";

// Config section, "Medicines" pill (NEW screen). A medicine = a `products` row; this pane edits its defaults for Bill Entry:
// name, pack size, manufacturer code, GST %, purchase rate (+ selling price). HSN is saved in the medicine form (the column is kept
// and never sent from here - the API leaves a missing key alone). The list is the cached full product list, searched in the
// browser (GET /api/products?q= does not look at pack / mfg).
//
// PUT = the WHOLE product goes back (decision "poora product wapas bhejna"): the backend's PUT rewrites every legacy field, so
// stock_qty / barcode / supplier_id / imei / brand / category / warranty / min stock are read from the product and sent unchanged.
interface FormState {
  id: number | null; // null = Add
  orig: Product | null;
  name: string;
  pack_size: string;
  hsn_code: string;
  shelf_location: string;
  tablets_per_strip: string;
  category: string;
  mfg_code: string;
  gst_percent: string;
  purchase_price: string;
  selling_price: string;
}

const EMPTY_FORM: FormState = { id: null, orig: null, name: "", pack_size: "", hsn_code: "", shelf_location: "", tablets_per_strip: "", category: "", mfg_code: "", gst_percent: "", purchase_price: "", selling_price: "" };
const LIMIT = 300;
const str = (v: unknown): string => (v === null || v === undefined ? "" : String(v));
const blankNum = (s: string): boolean => s.trim() === "";
const badNum = (s: string): boolean => !blankNum(s) && !(Number.isFinite(Number(s)) && Number(s) >= 0);

export default function MedicinesPane() {
  const { can } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();

  const products = useProductsAll();
  const mfgs = useManufacturersAll();
  useToastOnError(products);
  useToastOnError(mfgs);

  const [input, setInput] = useState("");
  const [form, setForm] = useState<FormState | null>(null);
  const [saving, setSaving] = useState(false);
  const [del, setDel] = useState<{ id: number; name: string } | null>(null);
  const [deleting, setDeleting] = useState(false);

  const q = input.trim().toLowerCase();
  const all = products.data?.products;
  const rows = all?.filter(
    (p) =>
      !q ||
      [p.name, p.pack_size, p.shelf_location, p.mfg_code, p.barcode, p.brand].some((v) => (v || "").toLowerCase().includes(q)),
  );

  async function openEdit(id: number) {
    try {
      const d = await api.get<{ product: Product }>(`/api/products/${id}`);
      const p = d.product;
      setForm({
        id: p.id,
        orig: p,
        name: str(p.name),
        pack_size: str(p.pack_size),
        hsn_code: str(p.hsn_code),
        shelf_location: str(p.shelf_location),
        tablets_per_strip: str(p.tablets_per_strip),
        category: str(p.category),
        mfg_code: str(p.mfg_code),
        gst_percent: str(p.gst_percent ?? 0),
        purchase_price: str(p.purchase_price ?? 0),
        selling_price: str(p.selling_price ?? 0),
      });
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }

  async function onSave() {
    if (!form) return;
    const name = form.name.trim();
    if (!name) return void toast("Medicine name is required.", "error");
    if (badNum(form.gst_percent) || badNum(form.purchase_price) || badNum(form.selling_price)) {
      return void toast("GST, rate aur selling sahi number hone chahiye (0 ya zyada).", "error");
    }
    const rate = blankNum(form.purchase_price) ? 0 : Number(form.purchase_price);
    const gst = blankNum(form.gst_percent) ? 0 : Number(form.gst_percent);
    const o = form.orig;
    // Selling: blank on Add = rate x 1.2 (the same default a new product gets from Bill Entry); blank on Edit = keep the old one.
    const selling = !blankNum(form.selling_price) ? Number(form.selling_price) : o ? (o.selling_price ?? 0) : r2(rate * 1.2);
    const payload = {
      name,
      brand: o?.brand ?? "",
      category: form.category.trim(),
      imei: o?.imei ?? "",
      barcode: o?.barcode ?? "",
      warranty_months: o?.warranty_months ?? 0,
      purchase_price: rate,
      selling_price: selling,
      stock_qty: o?.stock_qty ?? 0,
      gst_percent: gst,
      low_stock_threshold: o?.low_stock_threshold ?? 0,
      supplier_id: o?.supplier_id ?? null,
      pack_size: form.pack_size.trim(),
      hsn_code: form.hsn_code.trim(),
      shelf_location: form.shelf_location.trim(),
      tablets_per_strip: form.tablets_per_strip.trim(),
      mfg_code: form.mfg_code.trim().toUpperCase(),
    };
    setSaving(true);
    try {
      if (form.id !== null) {
        await api.put(`/api/products/${form.id}`, payload);
        toast("Medicine updated.");
      } else {
        await api.post("/api/products", payload);
        toast("Medicine added.");
      }
      setForm(null);
      await queryClient.invalidateQueries({ queryKey: ["products"] });
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  }

  async function onConfirmDelete() {
    if (!del) return;
    setDeleting(true);
    try {
      await api.delete(`/api/products/${del.id}`);
      toast("Medicine deleted.");
      setDel(null);
      await queryClient.invalidateQueries({ queryKey: ["products"] });
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setDeleting(false);
    }
  }

  const set = (k: keyof FormState) => (e: { target: { value: string } }) => setForm((f) => (f ? { ...f, [k]: e.target.value } : f));
  const shown = rows?.slice(0, LIMIT);

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md-4">
            <h6 className="fw-bold mb-0">
              Medicines <span className="text-muted fw-normal">{rows ? `${rows.length} medicine(s)` : ""}</span>
            </h6>
          </div>
          <div className="col-7 col-md-5">
            <input className="form-control" placeholder="Search name, pack, mfg, barcode…" value={input} onChange={(e) => setInput(e.target.value)} />
          </div>
          <div className="col-5 col-md-3 text-end">
            {can("inventory.add") && (
              <button type="button" className="btn btn-brand w-100" onClick={() => setForm({ ...EMPTY_FORM })}>
                + Add
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="card-s p-3">
        <div className="table-responsive">
          <table className="table table-hover align-middle mb-0">
            <thead>
              <tr>
                <th>Medicine</th>
                <th>Pack</th>
                <th>Mfg</th>
                <th>GST%</th>
                <th>Rate ₹</th>
                <th>Sell ₹</th>
                <th>Stock</th>
                <th className="text-center">Actions</th>
              </tr>
            </thead>
            <tbody>
              {shown?.map((p) => (
                <tr key={p.id}>
                  <td className="fw-semibold">{p.name}</td>
                  <td>{p.pack_size || "-"}{p.shelf_location && <div className="text-muted small">{p.shelf_location}</div>}</td>
                  <td>{p.mfg_code || "-"}</td>
                  <td>{p.gst_percent || 0}%</td>
                  <td>{fc(p.purchase_price)}</td>
                  <td>{fc(p.selling_price)}</td>
                  <td>{formatMedicineQuantity(p.stock_qty, p.tablets_per_strip)}</td>
                  <td className="text-center">
                    {can("inventory.edit") && (
                      <button type="button" className="btn btn-sm btn-outline-primary me-1" title="Edit" onClick={() => openEdit(p.id)}>
                        Edit
                      </button>
                    )}
                    {can("inventory.delete") && (
                      <button type="button" className="btn btn-sm btn-outline-danger" title="Delete" onClick={() => setDel({ id: p.id, name: p.name })}>
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {rows && rows.length === 0 && <div className="text-muted text-center py-4">No medicines found.</div>}
        {rows && rows.length > LIMIT && <div className="text-muted small pt-2">Pehle {LIMIT} dikh rahe hain — search se chhota karo.</div>}
      </div>

      {form && (
        <Modal
          title={form.id !== null ? "Edit Medicine" : "Add Medicine"}
          onClose={() => setForm(null)}
          footer={
            <>
              <button type="button" className="btn btn-secondary" onClick={() => setForm(null)}>
                Cancel
              </button>
              <button type="button" className="btn btn-brand" onClick={onSave} disabled={saving}>
                Save
              </button>
            </>
          }
        >
          <div className="modal-body">
            <form onSubmit={(e) => e.preventDefault()}>
              <Field id="medName" label="Name *" wrap="mb-2" value={form.name} onChange={set("name")} />
              <div className="mb-2">
                <label className="form-label" htmlFor="medCategory">Category</label>
                <CategoryPicker id="medCategory" value={form.category} onChange={(v) => setForm((f) => (f ? { ...f, category: v } : f))} />
              </div>
              <div className="row g-2 mb-2">
                <Field id="medPack" label="Pack" wrap="col-6" placeholder="e.g. 10x10" value={form.pack_size} onChange={set("pack_size")} />
                <Field id="medHsn" label="HSN code" wrap="col-6" maxLength={20} value={form.hsn_code} onChange={set("hsn_code")} />
                <Field id="medShelf" label="Rack / shelf" wrap="col-6" value={form.shelf_location} onChange={set("shelf_location")} />
                <Field id="medStrip" label="Tablets per strip" wrap="col-6" value={form.tablets_per_strip} onChange={set("tablets_per_strip")} />
                {form.tablets_per_strip && <div className="col-12 small text-muted">Use per-tablet stock and prices. Check existing stock in Inventory before enabling this.</div>}
                <div className="col-6">
                  <label className="form-label" htmlFor="medMfg">Mfg</label>
                  <TypeAhead<Manufacturer>
                    id="medMfg"
                    className="form-control"
                    placeholder="code ya naam"
                    items={mfgs.data?.manufacturers ?? []}
                    keysOf={(m) => [m.code, m.name]}
                    labelOf={(m) => m.code}
                    hintOf={(m) => m.name}
                    rowKey={(m) => m.id}
                    text={form.mfg_code}
                    onText={(t) => setForm((f) => (f ? { ...f, mfg_code: t } : f))}
                    onPick={(m) => setForm((f) => (f ? { ...f, mfg_code: m.code } : f))}
                  />
                </div>
              </div>
              <div className="row g-2 mb-2">
                <Field id="medGst" label="GST %" wrap="col-4" type="number" min="0" step="0.01" value={form.gst_percent} onChange={set("gst_percent")} />
                <Field id="medRate" label="Purchase rate ₹" wrap="col-4" type="number" min="0" step="0.01" value={form.purchase_price} onChange={set("purchase_price")} />
                <Field
                  id="medSell"
                  label="Selling ₹"
                  wrap="col-4"
                  type="number"
                  min="0"
                  step="0.01"
                  placeholder={form.id === null ? "khaali = rate x 1.2" : ""}
                  value={form.selling_price}
                  onChange={set("selling_price")}
                />
              </div>
              {form.id !== null && <div className="text-muted small">Stock, barcode, supplier jaisa hai waisa hi rahega.</div>}
            </form>
          </div>
        </Modal>
      )}

      {del && <ConfirmDeleteModal name={del.name} busy={deleting} onConfirm={onConfirmDelete} onClose={() => setDel(null)} />}
    </>
  );
}
