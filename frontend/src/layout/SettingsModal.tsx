import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";
import ScannerSettingsPane from "../pages/ScannerSettingsPane";

// Port of the legacy "Shop Settings" modal (templates/client/index.html: markup L760-L781, open L3279-L3286,
// save L3288-L3297). Opened from the navbar gear button; GET /api/settings fills the fields every time it opens.
// Export Backup = plain link to GET /api/backup/export (legacy L770); Import Backup = file picker -> confirm -> POST
// /api/backup/import -> reload (legacy L3299-L3309). Backend = Step 4q.
interface SettingsResponse {
  settings: { name: string; address: string; phone: string };
}

export default function SettingsModal({ onClose }: { onClose: () => void }) {
  const { can } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const [phone, setPhone] = useState("");
  const [saving, setSaving] = useState(false);
  const [tab, setTab] = useState<"shop" | "scanner">("shop");

  useEffect(() => {
    let live = true;
    api
      .get<SettingsResponse>("/api/settings")
      .then((d) => {
        if (!live) return;
        setName(d.settings.name || "");
        setAddress(d.settings.address || "");
        setPhone(d.settings.phone || "");
      })
      .catch((err) => {
        if (live) toast(errorMessage(err), "error");
      });
    return () => {
      live = false;
    };
  }, [toast]);

  async function onSave() {
    const shopName = name.trim() || "Mobile Shop Manager"; // legacy fallback (L3289)
    const shopAddress = address.trim();
    const shopPhone = phone.trim();
    setSaving(true);
    try {
      await api.post("/api/settings", { shopName, shopAddress, shopPhone });
      // Header + footer read this query (AppLayout) — legacy wrote the new name straight into both (L3293-L3294).
      queryClient.setQueryData(["shop", "settings"], {
        success: true,
        settings: { name: shopName, address: shopAddress, phone: shopPhone },
      });
      toast("Settings saved.");
      onClose();
    } catch (err) {
      toast(errorMessage(err), "error");
      setSaving(false);
    }
  }

  const fileRef = useRef<HTMLInputElement>(null);

  async function onImportFile(file: File | undefined) {
    if (!file) return;
    if (!window.confirm("Importing will REPLACE all current data. Continue?")) return;
    try {
      const data = JSON.parse(await file.text()) as Record<string, unknown>;
      await api.post("/api/backup/import", data);
      toast("Restored. Reloading…");
      window.setTimeout(() => window.location.reload(), 1200);
    } catch {
      toast("Invalid backup file.", "error"); // legacy shows this for every failure, parse error or server error
    }
  }

  return (
    <Modal
      title="Shop Settings"
      size={tab === "scanner" ? "lg" : undefined}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
          {tab === "shop" && can("settings.edit") && (
            <button type="button" className="btn btn-brand" onClick={onSave} disabled={saving}>
              Save
            </button>
          )}
        </>
      }
    >
      <div className="modal-body">
        <ul className="nav nav-pills nav-fill mb-3">
          <li className="nav-item">
            <button type="button" className={`nav-link ${tab === "shop" ? "active" : ""}`} onClick={() => setTab("shop")}>
              Shop Info &amp; Backup
            </button>
          </li>
          <li className="nav-item">
            <button type="button" className={`nav-link ${tab === "scanner" ? "active" : ""}`} onClick={() => setTab("scanner")}>
              Mobile Scanner
            </button>
          </li>
        </ul>
        {tab === "scanner" ? (
          <ScannerSettingsPane />
        ) : (
          <>
        <Field id="settingShopName" label="Shop Name" wrap="mb-2" value={name} onChange={(e) => setName(e.target.value)} />
        <Field id="settingShopAddress" label="Address" wrap="mb-2" value={address} onChange={(e) => setAddress(e.target.value)} />
        <Field id="settingShopPhone" label="Phone" wrap="mb-3" value={phone} onChange={(e) => setPhone(e.target.value)} />
        <hr />
        <div className="d-flex gap-2 flex-wrap">
          {can("backup.export") && (
            <a href="/api/backup/export" className="btn btn-outline-secondary">
              Export Backup
            </a>
          )}
          {can("backup.import") && (
            <>
              <button type="button" className="btn btn-outline-warning" onClick={() => fileRef.current?.click()}>
                Import Backup
              </button>
              <input
                ref={fileRef}
                type="file"
                accept=".json"
                className="d-none"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  void onImportFile(f);
                }}
              />
            </>
          )}
        </div>
          </>
        )}
      </div>
    </Modal>
  );
}
