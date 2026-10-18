import { api } from "./api";

// Bill Entry "Scan Bill": the photo is shrunk in the browser (phone photos are 4-8 MB), sent to POST /api/purchases/scan
// and the backend asks Gemini (the API key never reaches the browser). The answer is only a SUGGESTION for the grid.

export interface ScanItem {
  item_name: string;
  mrp: string;
  pack: string;
  mfg: string;
  batch_no: string;
  exp: string; // MM/YY or ""
  gst: string;
  qty: string;
  free: string;
  rate: string;
  disc: string;
  warn: string; // "" or why this row needs a human look
}

export interface ScanBill {
  supplier_name: string;
  invoice_no: string;
  invoice_date: string; // YYYY-MM-DD or ""
  cash_discount_percent: string;
  printed_total: string;
  items: ScanItem[];
  warnings: string[];
}

const MAX_SIDE = 2000; // dot-matrix print needs the pixels; 2000 px long side is ~0.4-0.8 MB as JPEG
const SENDABLE = ["image/jpeg", "image/png", "image/webp"];

function loadImage(file: File): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      resolve(img);
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("decode"));
    };
    img.src = url;
  });
}

function fileToBase64(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",")[1] ?? "");
    r.onerror = () => reject(new Error("read"));
    r.readAsDataURL(file);
  });
}

/** Photo -> {image_base64, mime_type}: long side <= 2000 px, JPEG 0.85. If the browser cannot decode the file
 *  (e.g. HEIC) but it already is a JPG / PNG / WEBP, the original is sent; otherwise an error with a readable message. */
export async function prepareBillImage(file: File): Promise<{ image_base64: string; mime_type: string }> {
  try {
    const img = await loadImage(file);
    const scale = Math.min(1, MAX_SIDE / Math.max(img.naturalWidth, img.naturalHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("canvas");
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((res) => canvas.toBlob(res, "image/jpeg", 0.85));
    if (!blob) throw new Error("encode");
    return { image_base64: await fileToBase64(blob), mime_type: "image/jpeg" };
  } catch {
    if (SENDABLE.includes(file.type) && file.size <= 6 * 1024 * 1024) {
      return { image_base64: await fileToBase64(file), mime_type: file.type };
    }
    throw new Error("Yeh photo khul nahi paayi. JPG / PNG photo lo (HEIC nahi).");
  }
}

export async function scanBillPhoto(file: File): Promise<ScanBill> {
  const body = await prepareBillImage(file);
  const res = await api.post<{ bill: ScanBill }>("/api/purchases/scan", body);
  return res.bill;
}

const norm = (s: string): string => s.toLowerCase().replace(/[^a-z0-9]+/g, "");

/** Best supplier for the scanned seller name: exact normalised match first, then one name containing the other
 *  (needs 5+ letters so "AGENCY" alone never matches). null = no confident match (the user picks). */
export function matchSupplier<T extends { agency_name: string }>(name: string, suppliers: readonly T[]): T | null {
  const n = norm(name);
  if (!n) return null;
  const exact = suppliers.find((s) => norm(s.agency_name) === n);
  if (exact) return exact;
  const loose = suppliers.filter((s) => {
    const m = norm(s.agency_name);
    return m.length >= 5 && n.length >= 5 && (m.includes(n) || n.includes(m));
  });
  return loose.length === 1 ? loose[0] : null;
}

export { norm as normName };
