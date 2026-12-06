import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { useProductsAll, type Product } from "../lib/queries";
import Modal from "./Modal";
import ProductAutocomplete from "./ProductAutocomplete";
import { useToast } from "./Toast";

interface UnknownBarcodeModalProps {
  barcode: string;
  barcodeFormat?: string;
  gtin?: string | null;
  batchNo?: string | null;
  expiryDate?: string | null;
  allowMapping?: boolean;
  onMapped: (product: Product) => void;
  onClose: () => void;
}

export default function UnknownBarcodeModal({
  barcode,
  barcodeFormat,
  gtin,
  batchNo,
  expiryDate,
  allowMapping = true,
  onMapped,
  onClose,
}: UnknownBarcodeModalProps) {
  const { can } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const products = useProductsAll();
  const [searchText, setSearchText] = useState("");
  const [picked, setPicked] = useState<Product | null>(null);
  const [saving, setSaving] = useState(false);

  const canMap = allowMapping && can("inventory.edit");
  const canAdd = can("inventory.add");

  async function handleMap() {
    if (!picked) return;
    setSaving(true);
    try {
      await api.post("/api/scanner/mappings", {
        product_id: picked.id,
        barcode,
        barcode_type: barcodeFormat || "EAN_13",
        gtin: gtin || undefined,
      });
      toast(`Mapped barcode to ${picked.name}.`, "info");
      onMapped({ ...picked, barcode: picked.barcode || barcode });
      onClose();
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  }

  function handleAddNew() {
    onClose();
    navigate(`/inventory?new_barcode=${encodeURIComponent(barcode)}`);
  }

  return (
    <Modal
      title="Product Not Found"
      onClose={onClose}
      footer={
        <div className="d-flex w-100 justify-content-between align-items-center flex-wrap gap-2">
          <div>
            {canAdd && (
              <button type="button" className="btn btn-outline-primary btn-sm" onClick={handleAddNew}>
                + Add New Product
              </button>
            )}
          </div>
          <div className="d-flex gap-2">
            <button type="button" className="btn btn-secondary btn-sm" onClick={onClose}>
              Cancel
            </button>
            {canMap && (
              <button type="button" className="btn btn-brand btn-sm" disabled={!picked || saving} onClick={handleMap}>
                {saving ? "Mapping…" : "Map Barcode & Add"}
              </button>
            )}
          </div>
        </div>
      }
    >
      <div className="modal-body">
        <div className="alert alert-warning py-2 small mb-3">
          <div>
            <strong>Scanned Code:</strong> <code>{barcode}</code>
            {barcodeFormat ? <span className="ms-2 badge bg-secondary">{barcodeFormat}</span> : null}
          </div>
          {(gtin || batchNo || expiryDate) && (
            <div className="mt-1 text-muted">
              {gtin ? <span className="me-2">GTIN: {gtin}</span> : null}
              {batchNo ? <span className="me-2">Batch: {batchNo}</span> : null}
              {expiryDate ? <span>Exp: {expiryDate}</span> : null}
            </div>
          )}
        </div>

        {canMap ? (
          <div>
            <label className="form-label small fw-semibold">Map this barcode to an existing product</label>
            <ProductAutocomplete
              products={products.data?.products ?? []}
              text={searchText}
              onText={(val) => {
                setSearchText(val);
                if (!val) setPicked(null);
              }}
              onPick={(p) => {
                setPicked(p);
                if (p) setSearchText(p.name);
              }}
            />
            {picked && (
              <div className="mt-2 p-2 border rounded bg-light small">
                <div className="fw-semibold">{picked.name}</div>
                <div className="text-muted">
                  Stock: {picked.stock_qty} · Price: ₹{picked.selling_price}
                  {picked.barcode ? ` · Existing barcode: ${picked.barcode} (kept as primary)` : ""}
                </div>
              </div>
            )}
          </div>
        ) : (
          <div className="text-muted small">
            You do not have permission to map unknown barcodes. Ask an authorized manager or add the product in Inventory.
          </div>
        )}
      </div>
    </Modal>
  );
}
