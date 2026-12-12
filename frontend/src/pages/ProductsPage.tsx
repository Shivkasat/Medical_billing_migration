import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import type { ScanResolveResult } from "../lib/scannerTypes";
import { useDesktopScannerBridge } from "../lib/useDesktopScannerBridge";
import BarcodeCameraScanner from "../ui/BarcodeCameraScanner";
import ConnectScannerModal from "../ui/ConnectScannerModal";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fc } from "../lib/format";
import { formatMedicineQuantity } from "../lib/sales";
import { useSuppliersAll, type Product } from "../lib/queries";
import { useDebounced, useToastOnError } from "../lib/hooks";
import ConfirmDeleteModal from "../ui/ConfirmDeleteModal";
import Field from "../ui/Field";
import CategoryPicker from "../ui/CategoryPicker";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";

// Port of the legacy Inventory tab (templates/client/index.html): tab L175-L196, #productModal L511-L540;
// JS loadProducts L929-L957, search debounce L959-L963, Low filter L965-L970, Add L972-L979, Auto barcode L981-L984,
// supplier dropdown L986-L993, openEditProduct L995-L1018, save L1020-L1043, delete (product branch) L1047-L1060.
// Differences: icons -> text labels (A35); on Edit, empty text fields stay empty (legacy `p[key] ?? 0` put a literal
// "0" into Brand / Category / IMEI / Barcode of a product that had none, and saving then stored it).
// Not here: the batches view (GET /api/products/{id}/batches) — legacy never calls it; awaiting the owner's OK.
interface FormState {
  id: number | null;
  name: string;
  brand: string;
  category: string;
  shelf_location: string;
  tablets_per_strip: string;
  imei: string;
  barcode: string;
  purchase_price: string;
  selling_price: string;
  stock_qty: string;
  gst_percent: string;
  low_stock_threshold: string;
  warranty_months: string;
  supplier_id: string;
}

const EMPTY: FormState = {
  id: null, name: "", brand: "", category: "", shelf_location: "", tablets_per_strip: "", imei: "", barcode: "",
  purchase_price: "", selling_price: "", stock_qty: "", gst_percent: "0", low_stock_threshold: "5",
  warranty_months: "0", supplier_id: "",
};

const str = (v: unknown): string => (v === null || v === undefined ? "" : String(v));

export default function ProductsPage() {
  const { can } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const [scannerModalOpen, setScannerModalOpen] = useState(false);
  const [cameraModalOpen, setCameraModalOpen] = useState(false);
  const toast = useToast();
  const queryClient = useQueryClient();

  const [input, setInput] = useState("");
  const [lowOnly, setLowOnly] = useState(false);
  const [form, setForm] = useState<FormState | null>(null);
  const [saving, setSaving] = useState(false);
  const [del, setDel] = useState<{ id: number; name: string } | null>(null);
  const [deleting, setDeleting] = useState(false);


  const q = useDebounced(input.trim());
  const list = useQuery({
    queryKey: ["products", "list", q],
    queryFn: () => api.get<{ products: Product[] }>(q ? `/api/products?q=${encodeURIComponent(q)}` : "/api/products"),
    placeholderData: keepPreviousData,
  });
  const suppliers = useSuppliersAll();
  useToastOnError(list);
  useToastOnError(suppliers);

  const all = list.data?.products;
  const prods = all?.filter((p) => !lowOnly || p.stock_qty < (p.low_stock_threshold || 5));
  const supplierName = (id: number | null) => suppliers.data?.suppliers.find((s) => s.id === id)?.agency_name;

  async function openEdit(id: number) {
    try {
      const d = await api.get<{ product: Product }>(`/api/products/${id}`);
      const p = d.product;
      setForm({
        id: p.id,
        name: str(p.name),
        brand: str(p.brand),
        category: str(p.category),
        shelf_location: str(p.shelf_location),
        tablets_per_strip: str(p.tablets_per_strip),
        imei: str(p.imei),
        barcode: str(p.barcode),
        purchase_price: str(p.purchase_price ?? 0),
        selling_price: str(p.selling_price ?? 0),
        stock_qty: str(p.stock_qty ?? 0),
        gst_percent: str(p.gst_percent ?? 0),
        low_stock_threshold: str(p.low_stock_threshold ?? 0),
        warranty_months: str(p.warranty_months ?? 0),
        supplier_id: str(p.supplier_id),
      });
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }

  async function autoBarcode() {
    try {
      const d = await api.get<{ barcode: string }>("/api/products/generate-barcode");
      setForm((f) => (f ? { ...f, barcode: d.barcode } : f));
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }

  async function onSave() {
    if (!form) return;
    const name = form.name.trim();
    if (!name) {
      toast("Product name is required.", "error");
      return;
    }
    // Same body as legacy: number fields are sent as the raw input strings (`value || 0`).
    const payload = {
      name,
      brand: form.brand.trim(),
      category: form.category.trim(),
      shelf_location: form.shelf_location.trim(),
      tablets_per_strip: form.tablets_per_strip.trim(),
      imei: form.imei.trim(),
      barcode: form.barcode.trim(),
      purchase_price: form.purchase_price || 0,
      selling_price: form.selling_price || 0,
      stock_qty: form.stock_qty || 0,
      gst_percent: form.gst_percent || 0,
      low_stock_threshold: form.low_stock_threshold || 5,
      warranty_months: form.warranty_months || 0,
      supplier_id: form.supplier_id || null,
    };
    setSaving(true);
    try {
      if (form.id !== null) {
        await api.put(`/api/products/${form.id}`, payload);
        toast("Product updated.");
      } else {
        await api.post("/api/products", payload);
        toast("Product added.");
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
      toast("Product deleted.");
      setDel(null);
      await queryClient.invalidateQueries({ queryKey: ["products"] });
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setDeleting(false);
    }
  }

  const set = (k: keyof FormState) => (e: { target: { value: string } }) =>
    setForm((f) => (f ? { ...f, [k]: e.target.value } : f));

  useEffect(() => {
    const nb = searchParams.get("new_barcode");
    if (nb && can("inventory.add")) {
      setForm({ ...EMPTY, barcode: nb });
      setSearchParams({}, { replace: true });
    }
  }, [searchParams, setSearchParams, can]);

  function handleInventoryScan(res: ScanResolveResult): { accepted: boolean; message: string } {
    if (res.found && res.product) {
      setInput(res.product.barcode || res.product.name);
      toast(`Found: ${res.product.name} (Stock: ${res.product.stock_qty})`, "info");
      return { accepted: true, message: `Found ${res.product.name}` };
    }
    if (res.status === "not_found" && res.raw_code && can("inventory.add")) {
      setForm({ ...EMPTY, barcode: res.raw_code });
      toast(`Barcode ${res.raw_code} not found — ready to add.`, "warning");
      return { accepted: false, message: "Not found — add new product" };
    }
    toast(res.detail || "Product not found.", "warning");
    return { accepted: false, message: res.detail || "Not found" };
  }

  const scannerBridge = useDesktopScannerBridge({
    module: "inventory",
    onScanReceived: handleInventoryScan,
  });

  async function resolveCameraScan(rawCode: string, format: string) {
    try {
      const res = await api.post<{ success: boolean } & ScanResolveResult>("/api/scanner/resolve", {
        raw_code: rawCode,
        barcode_format: format,
        module: "inventory",
      });
      handleInventoryScan(res);
      setCameraModalOpen(false);
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md-4">
            <h6 className="fw-bold mb-0">
              Inventory{" "}
              <span className="text-muted fw-normal fs-6">
                {prods ? `${prods.length} product${prods.length !== 1 ? "s" : ""}` : ""}
              </span>
            </h6>
          </div>
          <div className="col-7 col-md-4">
            <input
              className="form-control"
              placeholder="Search name, brand, IMEI, barcode…"
              value={input}
              onChange={(e) => setInput(e.target.value)}
            />
          </div>
          <div className="col-5 col-md-4 d-flex gap-2 justify-content-end flex-wrap">
            <button
              type="button"
              className={`btn btn-sm ${scannerBridge.deviceConnected ? "btn-success" : "btn-outline-primary"}`}
              onClick={() => setScannerModalOpen(true)}
            >
              {scannerBridge.deviceConnected ? "📱 Paired" : "📱 Scanner"}
            </button>
            <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => setCameraModalOpen(true)}>
              📷
            </button>
            <button
              type="button"
              className={`btn btn-sm ${lowOnly ? "btn-warning" : "btn-outline-warning"}`}
              onClick={() => setLowOnly((v) => !v)}
            >
              Low
            </button>
            {can("inventory.add") && (
              <button type="button" className="btn btn-brand" onClick={() => setForm({ ...EMPTY })}>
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
                <th>Product</th>
                <th>Barcode</th>
                <th>Stock</th>
                <th>Buy ₹</th>
                <th>Sell ₹</th>
                <th>GST%</th>
                <th>Supplier</th>
                <th className="text-center">Actions</th>
              </tr>
            </thead>
            <tbody>
              {prods?.map((p) => {
                const thr = p.low_stock_threshold || 5;
                const isLow = p.stock_qty < thr;
                return (
                  <tr key={p.id}>
                    <td>
                      <div className="fw-semibold">{p.name}</div>
                      <small className="text-muted">
                        {p.brand || ""}
                        {p.category ? " · " + p.category : ""}
                        {p.shelf_location ? " · " + p.shelf_location : ""}
                      </small>
                      {p.imei ? (
                        <>
                          <br />
                          <small>IMEI:{p.imei}</small>
                        </>
                      ) : null}
                    </td>
                    <td>
                      <small>{p.barcode || "-"}</small>
                    </td>
                    <td>
                      <span className={`badge ${isLow ? "badge-low" : "badge-ok"}`}>{formatMedicineQuantity(p.stock_qty, p.tablets_per_strip)}</span>
                      <br />
                      <small className="text-muted">Min:{thr}</small>
                    </td>
                    <td>{fc(p.purchase_price)}</td>
                    <td>{fc(p.selling_price)}</td>
                    <td>{p.gst_percent || 0}%</td>
                    <td>
                      <small>{supplierName(p.supplier_id) ?? "-"}</small>
                    </td>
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
                );
              })}
            </tbody>
          </table>
        </div>
        {prods && prods.length === 0 && <div className="text-muted text-center py-4">No products found.</div>}
      </div>

      {form && (
        <Modal
          title={form.id !== null ? "Edit Product" : "Add Product"}
          size="lg"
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
              <div className="row g-3">
                <Field id="productName" label="Name *" wrap="col-12 col-md-6" required value={form.name} onChange={set("name")} />
                <Field id="productBrand" label="Brand" wrap="col-6 col-md-3" value={form.brand} onChange={set("brand")} />
                <div className="col-6 col-md-3">
                  <label className="form-label" htmlFor="productCategory">Category</label>
                  <CategoryPicker id="productCategory" value={form.category} onChange={(v) => setForm((f) => (f ? { ...f, category: v } : f))} />
                </div>
                <Field id="productShelf" label="Rack / shelf" wrap="col-6" value={form.shelf_location} onChange={set("shelf_location")} />
                <Field id="productStrip" label="Tablets per strip" wrap="col-6" type="number" min={1} max={999} value={form.tablets_per_strip} onChange={set("tablets_per_strip")} />
                {form.tablets_per_strip && <div className="col-12 small text-muted">Use per-tablet stock and prices. Existing quantities and prices keep their saved values.</div>}
                <Field id="productImei" label="IMEI" wrap="col-12 col-md-6" value={form.imei} onChange={set("imei")} />
                <div className="col-12 col-md-6">
                  <label className="form-label" htmlFor="productBarcode">Barcode</label>
                  <div className="input-group">
                    <input id="productBarcode" className="form-control" value={form.barcode} onChange={set("barcode")} />
                    <button type="button" className="btn btn-outline-secondary" onClick={autoBarcode}>
                      Auto
                    </button>
                  </div>
                </div>
                <Field id="productPurchasePrice" label="Purchase ₹ *" wrap="col-6 col-md-3" type="number" min="0" step="0.01" value={form.purchase_price} onChange={set("purchase_price")} />
                <Field id="productSellingPrice" label="Selling ₹ *" wrap="col-6 col-md-3" type="number" min="0" step="0.01" value={form.selling_price} onChange={set("selling_price")} />
                <Field id="productStockQty" label="Stock *" wrap="col-4 col-md-2" type="number" min="0" value={form.stock_qty} onChange={set("stock_qty")} />
                <Field id="productGst" label="GST %" wrap="col-4 col-md-2" type="number" min="0" value={form.gst_percent} onChange={set("gst_percent")} />
                <Field id="productLowStockThreshold" label="Min Stock" wrap="col-4 col-md-2" type="number" min="0" value={form.low_stock_threshold} onChange={set("low_stock_threshold")} />
                <Field id="productWarranty" label="Warranty (mo)" wrap="col-6 col-md-2" type="number" min="0" value={form.warranty_months} onChange={set("warranty_months")} />
                <div className="col-12 col-md-10">
                  <label className="form-label" htmlFor="productSupplier">Supplier</label>
                  <select id="productSupplier" className="form-select" value={form.supplier_id} onChange={set("supplier_id")}>
                    <option value="">-- No Supplier --</option>
                    {suppliers.data?.suppliers.map((s) => (
                      <option key={s.id} value={String(s.id)}>
                        {s.agency_name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </form>
          </div>
        </Modal>
      )}

      {del && <ConfirmDeleteModal name={del.name} busy={deleting} onConfirm={onConfirmDelete} onClose={() => setDel(null)} />}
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
          title="Scan Product Barcode"
          onClose={() => setCameraModalOpen(false)}
          footer={
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setCameraModalOpen(false)}>
              Close
            </button>
          }
        >
          <div className="modal-body">
            <BarcodeCameraScanner compact onDetect={(d) => void resolveCameraScan(d.rawValue, d.format)} />
          </div>
        </Modal>
      )}
    </>
  );
}
