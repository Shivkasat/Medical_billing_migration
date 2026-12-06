export type BarcodeClassification =
  | "product"
  | "gs1_pharma"
  | "upi_payment"
  | "url"
  | "pairing_qr"
  | "rejected";

export interface ParsedBarcodeClient {
  raw: string;
  classification: BarcodeClassification;
  barcodeFormat: string;
  gtin?: string;
  batchNo?: string;
  mfgDate?: string;
  expiryDate?: string;
  serialNo?: string;
  reason?: string;
  pairingParams?: { sessionId?: string; token?: string; code?: string };
}

const GS = "\x1d";

function parseGs1Date(raw: string): string | undefined {
  if (!/^\d{6}$/.test(raw)) return undefined;
  const yy = parseInt(raw.slice(0, 2), 10);
  const mm = parseInt(raw.slice(2, 4), 10);
  let dd = parseInt(raw.slice(4, 6), 10);
  const year = yy < 80 ? 2000 + yy : 1900 + yy;
  if (mm < 1 || mm > 12) return undefined;
  const lastDay = new Date(year, mm, 0).getDate();
  if (dd === 0) dd = lastDay;
  if (dd < 1 || dd > lastDay) return undefined;
  return `${year}-${String(mm).padStart(2, "0")}-${String(dd).padStart(2, "0")}`;
}

export function classifyScannedCode(rawCode: string, formatHint = "UNKNOWN"): ParsedBarcodeClient {
  const raw = (rawCode || "").trim();
  if (!raw) {
    return { raw: "", classification: "rejected", barcodeFormat: formatHint, reason: "Empty barcode." };
  }
  const lower = raw.toLowerCase();

  // 1. UPI Payment QR
  if (lower.startsWith("upi://")) {
    return {
      raw,
      classification: "upi_payment",
      barcodeFormat: formatHint || "QR_CODE",
      reason: "UPI payment QR code detected. Payment QRs cannot be added as medicines.",
    };
  }

  // 2. Mediverse Pairing QR
  if (lower.includes("mobile-scanner") && (lower.includes("session=") || lower.includes("code="))) {
    try {
      const u = new URL(raw);
      return {
        raw,
        classification: "pairing_qr",
        barcodeFormat: formatHint || "QR_CODE",
        reason: "Mediverse pairing QR code.",
        pairingParams: {
          sessionId: u.searchParams.get("session") || undefined,
          token: u.searchParams.get("token") || undefined,
          code: u.searchParams.get("code") || undefined,
        },
      };
    } catch {
      return { raw, classification: "pairing_qr", barcodeFormat: formatHint || "QR_CODE" };
    }
  }

  // 3. URL (check GS1 Digital Link vs arbitrary website)
  if (lower.startsWith("http://") || lower.startsWith("https://") || lower.startsWith("www.")) {
    try {
      const u = new URL(raw.includes("://") ? raw : `https://${raw}`);
      const parts = u.pathname.split("/").filter(Boolean);
      if (parts.length >= 2 && parts[0] === "01" && /^\d{8,14}$/.test(parts[1])) {
        const ais: Record<string, string> = {};
        for (let i = 0; i < parts.length - 1; i += 2) {
          ais[parts[i]] = parts[i + 1];
        }
        return {
          raw,
          classification: "gs1_pharma",
          barcodeFormat: formatHint || "QR_CODE",
          gtin: ais["01"]?.padStart(14, "0"),
          batchNo: ais["10"] || u.searchParams.get("10") || undefined,
          mfgDate: parseGs1Date(ais["11"] || u.searchParams.get("11") || ""),
          expiryDate: parseGs1Date(ais["17"] || u.searchParams.get("17") || ""),
          serialNo: ais["21"] || u.searchParams.get("21") || undefined,
        };
      }
    } catch {
      // fall through to URL rejection
    }
    return {
      raw,
      classification: "url",
      barcodeFormat: formatHint || "QR_CODE",
      reason: "Website/marketing URL QR detected. Auto-navigation is blocked for security.",
    };
  }

  // 4. GS1 DataMatrix / GS1-128
  if (raw.startsWith("]d2") || raw.startsWith("]C1") || raw.startsWith("(01)") || raw.includes(GS)) {
    return {
      raw,
      classification: "gs1_pharma",
      barcodeFormat: formatHint || (raw.includes(GS) || raw.startsWith("]d2") ? "DATA_MATRIX" : "GS1_128"),
    };
  }

  // 5. Reject non-product QR payloads
  if (
    lower.startsWith("wifi:") ||
    lower.startsWith("begin:vcard") ||
    lower.startsWith("mailto:") ||
    lower.startsWith("tel:") ||
    raw.length > 80 ||
    raw.includes("\n")
  ) {
    return {
      raw,
      classification: "rejected",
      barcodeFormat: formatHint || "QR_CODE",
      reason: "Non-product QR payload detected.",
    };
  }

  return {
    raw,
    classification: "product",
    barcodeFormat: formatHint || "CODE_128",
  };
}

export function generateEventId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `evt-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

/**
 * Prevents duplicate detections caused by continuously holding a barcode in front of the camera.
 * Requires either `debounceMs` to elapse OR the barcode to leave the frame for `releaseGapMs` before re-accepting.
 */
export class ScanDebouncer {
  private lastCode = "";
  private lastAcceptedAt = 0;
  private lastSeenAt = 0;
  private debounceMs: number;
  private releaseGapMs: number;

  constructor(debounceMs = 1500, releaseGapMs = 600) {
    this.debounceMs = debounceMs;
    this.releaseGapMs = releaseGapMs;
  }

  setDebounceMs(ms: number) {
    this.debounceMs = Math.max(200, ms);
  }

  shouldAccept(code: string, now = Date.now()): boolean {
    const clean = code.trim();
    if (!clean) return false;

    if (clean !== this.lastCode) {
      this.lastCode = clean;
      this.lastAcceptedAt = now;
      this.lastSeenAt = now;
      return true;
    }

    const sinceLastSeen = now - this.lastSeenAt;
    const sinceLastAccepted = now - this.lastAcceptedAt;
    this.lastSeenAt = now;

    // Barcode was removed from view and presented again, or debounce window elapsed
    if (sinceLastSeen >= this.releaseGapMs && sinceLastAccepted >= 450) {
      this.lastAcceptedAt = now;
      return true;
    }
    if (sinceLastAccepted >= this.debounceMs) {
      this.lastAcceptedAt = now;
      return true;
    }
    return false;
  }

  reset() {
    this.lastCode = "";
    this.lastAcceptedAt = 0;
    this.lastSeenAt = 0;
  }
}
