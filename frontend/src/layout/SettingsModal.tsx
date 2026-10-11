import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";

// Port of the legacy "Shop Settings" modal (templates/client/index.html: markup L760-L781, open L3279-L3286,
// save L3288-L3297). Opened from the navbar gear button; GET /api/settings fills the fields every time it opens.
// Export / Import Backup (legacy L770-L772) are shown for backup.export / backup.import but stay disabled:
// their backend (/api/backup/*) is Step 4q and does not exist yet.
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

  const backupTitle = "Backup backend (Step 4q) abhi bana nahi";

  return (
    <Modal
      title="Shop Settings"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
          {can("settings.edit") && (
            <button type="button" className="btn btn-brand" onClick={onSave} disabled={saving}>
              Save
            </button>
          )}
        </>
      }
    >
      <div className="modal-body">
        <Field id="settingShopName" label="Shop Name" wrap="mb-2" value={name} onChange={(e) => setName(e.target.value)} />
        <Field id="settingShopAddress" label="Address" wrap="mb-2" value={address} onChange={(e) => setAddress(e.target.value)} />
        <Field id="settingShopPhone" label="Phone" wrap="mb-3" value={phone} onChange={(e) => setPhone(e.target.value)} />
        <hr />
        <div className="d-flex gap-2 flex-wrap">
          {can("backup.export") && (
            <button type="button" className="btn btn-outline-secondary" disabled title={backupTitle}>
              Export Backup
            </button>
          )}
          {can("backup.import") && (
            <button type="button" className="btn btn-outline-warning" disabled title={backupTitle}>
              Import Backup
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}
