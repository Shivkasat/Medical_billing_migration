import { lazy, Suspense, useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";
import ScannerSettingsPane from "../pages/ScannerSettingsPane";
const BackupRecoveryPane = __MEDVERSE_DESKTOP__ ? lazy(() => import("../pages/BackupRecoveryPane")) : null;

// Port of the legacy "Shop Settings" modal (templates/client/index.html: markup L760-L781, open L3279-L3286,
// save L3288-L3297). Opened from the navbar gear button; GET /api/settings fills the fields every time it opens.
interface SettingsResponse {
  settings: { name: string; address: string; phone: string };
}

export default function SettingsModal({ onClose }: { onClose: () => void }) {
  const { can, user } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const [phone, setPhone] = useState("");
  const [saving, setSaving] = useState(false);
  const [tab, setTab] = useState<"shop" | "scanner" | "backup">("shop");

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
    const shopName = name.trim() || "Mediverese"; // legacy fallback (L3289)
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

  return (
    <Modal
      title="Shop Settings"
      size={tab !== "shop" ? "lg" : undefined}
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
              Shop Info
            </button>
          </li>
          <li className="nav-item">
            <button type="button" className={`nav-link ${tab === "scanner" ? "active" : ""}`} onClick={() => setTab("scanner")}>
              Mobile Scanner
            </button>
          </li>
          {__MEDVERSE_DESKTOP__ && user?.is_owner && <li className="nav-item">
            <button type="button" className={`nav-link ${tab === "backup" ? "active" : ""}`} onClick={() => setTab("backup")}>Backup &amp; Recovery</button>
          </li>}
        </ul>
        {tab === "backup" && BackupRecoveryPane ? <Suspense fallback={<p>Loading backup controls?</p>}><BackupRecoveryPane /></Suspense> : tab === "scanner" ? (
          <ScannerSettingsPane />
        ) : (
          <>
        <Field id="settingShopName" label="Shop Name" wrap="mb-2" value={name} onChange={(e) => setName(e.target.value)} />
        <Field id="settingShopAddress" label="Address" wrap="mb-2" value={address} onChange={(e) => setAddress(e.target.value)} />
        <Field id="settingShopPhone" label="Phone" wrap="mb-3" value={phone} onChange={(e) => setPhone(e.target.value)} />
          </>
        )}
      </div>
    </Modal>
  );
}
