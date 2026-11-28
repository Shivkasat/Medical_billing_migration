import { waPhone } from "../lib/format.ts";

export type CardTemplateId =
  | "royal-gold"
  | "clinical-emerald"
  | "sapphire-exec"
  | "rose-ivory"
  | "medtech-minimal"
  | "herbal-heritage"
  | "neon-pulse"
  | "burgundy-platinum"
  | "daylight-care"
  | "glass-aura";

export type QrMode = "whatsapp" | "website" | "vcard" | "custom";

export interface CardTemplateMeta {
  id: CardTemplateId;
  code: string;
  name: string;
  category: "Luxury" | "Clinical" | "Modern" | "Heritage" | "24×7 Care";
  tagline: string;
  swatchPrimary: string;
  swatchAccent: string;
}

export interface CardProfile {
  shopName: string;
  tagline: string;
  ownerName: string;
  designation: string;
  phone: string;
  whatsapp: string;
  email: string;
  website: string;
  address: string;
  timings: string;
  dlNumber: string;
  gstin: string;
  logoDataUrl: string | null;
  services: string[];
  qrMode: QrMode;
  customQrUrl: string;
  showQrOnFront: boolean;
  showCompliance: boolean;
  accentOverride: string;
}

export const CARD_TEMPLATES: readonly CardTemplateMeta[] = [
  {
    id: "royal-gold",
    code: "01",
    name: "Royal Obsidian & Gold",
    category: "Luxury",
    tagline: "Flagship obsidian matte with champagne gold foil",
    swatchPrimary: "#0B0F19",
    swatchAccent: "#D4AF37",
  },
  {
    id: "clinical-emerald",
    code: "02",
    name: "Clinical Emerald Luxe",
    category: "Clinical",
    tagline: "Architectural emerald split panel with crisp white",
    swatchPrimary: "#064E3B",
    swatchAccent: "#10B981",
  },
  {
    id: "sapphire-exec",
    code: "03",
    name: "Midnight Sapphire Exec",
    category: "Modern",
    tagline: "Deep sapphire gradient with laser cyan prism",
    swatchPrimary: "#0F172A",
    swatchAccent: "#38BDF8",
  },
  {
    id: "rose-ivory",
    code: "04",
    name: "Pearl Ivory & Rose Gold",
    category: "Luxury",
    tagline: "Warm alabaster editorial card for wellness & derma",
    swatchPrimary: "#FDFBF7",
    swatchAccent: "#B76E79",
  },
  {
    id: "medtech-minimal",
    code: "05",
    name: "MedTech Swiss Minimal",
    category: "Clinical",
    tagline: "Ultra-clean hospital-grade Swiss layout",
    swatchPrimary: "#FFFFFF",
    swatchAccent: "#2563EB",
  },
  {
    id: "herbal-heritage",
    code: "06",
    name: "Ayurvedic & Herbal Crest",
    category: "Heritage",
    tagline: "Forest moss & antique brass heritage emblem",
    swatchPrimary: "#143326",
    swatchAccent: "#C89D54",
  },
  {
    id: "neon-pulse",
    code: "07",
    name: "Express 24×7 Neon Pulse",
    category: "24×7 Care",
    tagline: "Carbon black with ECG pulse & emergency clarity",
    swatchPrimary: "#111827",
    swatchAccent: "#14B8A6",
  },
  {
    id: "burgundy-platinum",
    code: "08",
    name: "Burgundy & Platinum B2B",
    category: "Luxury",
    tagline: "Executive maroon & platinum for doctors & stockists",
    swatchPrimary: "#4C0519",
    swatchAccent: "#E2E8F0",
  },
  {
    id: "daylight-care",
    code: "09",
    name: "Daylight Coral & Teal",
    category: "24×7 Care",
    tagline: "Warm family pharmacy wave with heart-cross badge",
    swatchPrimary: "#0D9488",
    swatchAccent: "#F43F5E",
  },
  {
    id: "glass-aura",
    code: "10",
    name: "Glassmorphic Aura",
    category: "Modern",
    tagline: "Next-gen frosted glass card over indigo aurora",
    swatchPrimary: "#312E81",
    swatchAccent: "#2DD4BF",
  },
];

export const SERVICE_PRESETS: readonly string[] = [
  "Free Home Delivery",
  "WhatsApp Rx Upload",
  "100% Genuine Medicines",
  "Chronic Care Refills",
  "Open 24×7 Emergency",
  "Branded & Generic",
  "BP & Sugar Check",
  "UPI & Cards Accepted",
];

export const TAGLINE_PRESETS: readonly string[] = [
  "Trusted Care · Genuine Medicines · Fast Delivery",
  "Your Neighbourhood Health & Wellness Partner",
  "24×7 Pharmacy · Free Home Delivery · WhatsApp Rx",
  "100% Authentic Allopathic, Surgical & Wellness Care",
];

export const DEFAULT_CARD_PROFILE: CardProfile = {
  shopName: "Apex Health Pharmacy",
  tagline: "Trusted Care · Genuine Medicines · Fast Delivery",
  ownerName: "",
  designation: "Proprietor & Reg. Pharmacist",
  phone: "",
  whatsapp: "",
  email: "",
  website: "",
  address: "",
  timings: "Mon–Sun: 8:00 AM – 10:30 PM",
  dlNumber: "",
  gstin: "",
  logoDataUrl: null,
  services: [
    "Free Home Delivery",
    "WhatsApp Rx Upload",
    "100% Genuine Medicines",
    "Chronic Care Refills",
    "Branded & Generic",
    "UPI & Cards Accepted",
  ],
  qrMode: "whatsapp",
  customQrUrl: "",
  showQrOnFront: true,
  showCompliance: true,
  accentOverride: "",
};

/** Splits long lines cleanly at word boundaries so SVG text never overflows card bounds. */
export function wrapText(text: string, maxChars: number, maxLines: number): string[] {
  const clean = (text || "").replace(/\s+/g, " ").trim();
  if (!clean) return [];
  const words = clean.split(" ");
  const lines: string[] = [];
  let current = "";

  for (const w of words) {
    const candidate = current ? `${current} ${w}` : w;
    if (candidate.length <= maxChars) {
      current = candidate;
    } else {
      if (current) lines.push(current);
      if (w.length > maxChars) {
        current = w.slice(0, maxChars - 1) + "…";
      } else {
        current = w;
      }
      if (lines.length === maxLines) {
        current = "";
        break;
      }
    }
  }
  if (current && lines.length < maxLines) lines.push(current);
  if (lines.length === maxLines) {
    const consumed = lines.join(" ").length;
    if (clean.length > consumed + 2 && !lines[maxLines - 1].endsWith("…")) {
      lines[maxLines - 1] = lines[maxLines - 1].slice(0, Math.max(1, maxChars - 1)) + "…";
    }
  }
  return lines;
}

export function buildVCard(p: CardProfile): string {
  const phone = (p.phone || p.whatsapp || "").trim();
  const wa = (p.whatsapp || "").trim();
  const lines = [
    "BEGIN:VCARD",
    "VERSION:3.0",
    `FN:${p.ownerName ? `${p.ownerName} (${p.shopName})` : p.shopName}`,
    `ORG:${p.shopName}`,
    p.designation ? `TITLE:${p.designation}` : "",
    phone ? `TEL;TYPE=WORK,VOICE:${phone}` : "",
    wa && wa !== phone ? `TEL;TYPE=CELL:${wa}` : "",
    p.email ? `EMAIL:${p.email}` : "",
    p.website ? `URL:${p.website}` : "",
    p.address ? `ADR;TYPE=WORK:;;${p.address.replace(/\n/g, ", ")};;;;` : "",
    p.dlNumber ? `NOTE:DL No: ${p.dlNumber}${p.gstin ? ` | GSTIN: ${p.gstin}` : ""}` : "",
    "END:VCARD",
  ].filter(Boolean);
  return lines.join("\n");
}

export function buildQrPayload(p: CardProfile): { data: string; label: string } {
  if (p.qrMode === "website" && p.website.trim()) {
    const raw = p.website.trim();
    const url = /^https?:\/\//i.test(raw) ? raw : `https://${raw}`;
    return { data: url, label: "SCAN TO ORDER ONLINE" };
  }
  if (p.qrMode === "custom" && p.customQrUrl.trim()) {
    return { data: p.customQrUrl.trim(), label: "SCAN FOR DETAILS" };
  }
  if (p.qrMode === "vcard") {
    return { data: buildVCard(p), label: "SCAN TO SAVE CONTACT" };
  }
  const waDigits = waPhone(p.whatsapp || p.phone);
  if (waDigits) {
    const msg = encodeURIComponent(`Hello ${p.shopName}, I would like to order medicines.`);
    return { data: `https://wa.me/${waDigits}?text=${msg}`, label: "SCAN FOR WHATSAPP Rx" };
  }
  if (p.website.trim()) {
    const raw = p.website.trim();
    return { data: /^https?:\/\//i.test(raw) ? raw : `https://${raw}`, label: "SCAN TO VISIT STORE" };
  }
  return { data: buildVCard(p), label: "SCAN TO SAVE CONTACT" };
}
