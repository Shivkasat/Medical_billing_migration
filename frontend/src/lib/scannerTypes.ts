export type ScannerConnectionMode = "wifi_lan" | "usb_tether" | "cloud";

export type ScannerModule =
  | "retail_billing"
  | "wholesale_billing"
  | "inventory"
  | "purchase_entry"
  | "sales_return"
  | "purchase_return"
  | "stock_adjustment"
  | "stock_verification"
  | "expiry_management"
  | "stock_transfer";

export interface ScannerCounter {
  id: number;
  name: string;
  code: string;
  branch_id: number | null;
  active_module: string;
}

export interface ScannerConfig {
  mobile_scanner_enabled: boolean;
  wifi_lan_enabled: boolean;
  usb_tethering_enabled: boolean;
  cloud_remote_enabled: boolean;
  direct_mobile_billing_enabled: boolean;
  max_devices_per_counter: number;
  max_devices_per_store: number;
  pairing_expiry_seconds: number;
  session_inactivity_seconds: number;
  auto_increment_qty: boolean;
  duplicate_debounce_ms: number;
  continuous_mode_default: boolean;
  sound_feedback_default: boolean;
  vibration_feedback_default: boolean;
  allow_unknown_barcode_mapping: boolean;
  batch_selection_policy: "fefo" | "prompt" | "exact_then_fefo";
  allowed_modules: string[];
  allowed_formats: string[];
  custom_server_url: string;
}

export interface ScannerProductMatch {
  id: number;
  name: string;
  brand?: string | null;
  barcode?: string | null;
  selling_price: number;
  purchase_price: number;
  gst_percent: number;
  hsn_code?: string | null;
  pack_size?: string | null;
  tablets_per_strip?: number | null;
  shelf_location?: string | null;
  stock_qty: number;
}

export interface ScannerBatchMatch {
  id: number;
  batch_no: string;
  expiry_date?: string | null;
  mrp?: number | null;
  purchase_price: number;
  gst_percent: number;
  hsn_code?: string | null;
  qty_remaining: number;
}

export interface ScanResolveResult {
  event_id?: string;
  status: "accepted" | "duplicate" | "not_found" | "out_of_stock" | "expired" | "rejected" | "error";
  classification: string;
  barcode_format?: string;
  raw_code?: string;
  found: boolean;
  detail?: string;
  allow_mapping?: boolean;
  auto_increment_qty?: boolean;
  batch_selection_policy?: string;
  requires_batch_choice?: boolean;
  product?: ScannerProductMatch;
  selected_batch?: ScannerBatchMatch | null;
  batches?: ScannerBatchMatch[];
  parsed?: {
    gtin?: string | null;
    product_code?: string | null;
    batch_no?: string | null;
    mfg_date?: string | null;
    expiry_date?: string | null;
    serial_no?: string | null;
  };
}

export interface ScannerDeviceItem {
  id: string;
  device_name: string;
  device_type: string;
  connection_mode: string;
  is_revoked: boolean;
  revoked_reason?: string | null;
  counter?: string | null;
  branch?: string | null;
  last_seen_at?: string | null;
  created_at?: string | null;
}

export interface PairingSessionInfo {
  session_id: string;
  pairing_code: string;
  pairing_token: string;
  pair_url: string;
  expires_at: string;
  expires_in_seconds: number;
  counter: { id: number; name: string; code: string };
  branch: { id: number; name: string } | null;
  module: string;
  connection_mode: ScannerConnectionMode;
  status: string;
}
