import type { InvoiceData } from "../lib/sales";

export type InvoiceTemplateId =
  | "classic-medical"
  | "modern-emerald"
  | "royal-navy"
  | "minimal-clean"
  | "warm-amber"
  | "gst-tax-pro"
  | "dot-matrix-80"
  | "dot-matrix-preprinted"
  | "thermal-80mm"
  | "thermal-58mm";

export type PaperSize = "A4" | "A5" | "dot-80" | "dot-a5" | "thermal-80" | "thermal-58";
export type LogoPosition = "left" | "center" | "right";
export type FontScale = "compact" | "normal" | "large";

export interface InvoiceTemplateMeta {
  id: InvoiceTemplateId;
  name: string;
  category: string;
  paper_default: PaperSize;
  primary_color: string;
  accent_color: string;
  description: string;
  is_dot_matrix: boolean;
  is_thermal: boolean;
}

export interface InvoiceTemplateConfig {
  template_id: InvoiceTemplateId;
  primary_color: string;
  accent_color: string;
  paper_size: PaperSize;
  tagline: string;
  gstin: string;
  dl_no: string;
  fssai_no: string;
  logo_data_url: string;
  shop_photo_data_url: string;
  logo_position: LogoPosition;
  show_logo: boolean;
  show_shop_photo: boolean;
  show_batch_expiry: boolean;
  show_barcode: boolean;
  show_gst_col: boolean;
  show_doctor: boolean;
  show_amount_words: boolean;
  show_signature: boolean;
  preprinted_mode: boolean;
  preprinted_top_mm: number;
  font_scale: FontScale;
  upi_id: string;
  bank_details: string;
  terms_text: string;
  footer_note: string;
  email_subject_tpl: string;
  email_intro: string;
}

export const DEFAULT_INVOICE_CONFIG: InvoiceTemplateConfig = {
  template_id: "classic-medical",
  primary_color: "#0f4c81",
  accent_color: "#0ea5e9",
  paper_size: "A4",
  tagline: "",
  gstin: "",
  dl_no: "",
  fssai_no: "",
  logo_data_url: "",
  shop_photo_data_url: "",
  logo_position: "left",
  show_logo: true,
  show_shop_photo: false,
  show_batch_expiry: true,
  show_barcode: true,
  show_gst_col: true,
  show_doctor: true,
  show_amount_words: true,
  show_signature: true,
  preprinted_mode: false,
  preprinted_top_mm: 25,
  font_scale: "normal",
  upi_id: "",
  bank_details: "",
  terms_text: "Goods once sold will not be taken back or exchanged without original bill.",
  footer_note: "Thank you for your visit! Get well soon.",
  email_subject_tpl: "Invoice {invoice_no} from {store_name}",
  email_intro: "Thank you for shopping with us. Please find your invoice details below.",
};

export const COLOR_PALETTES: readonly { name: string; primary: string; accent: string }[] = [
  { name: "Medical Navy", primary: "#0f4c81", accent: "#0ea5e9" },
  { name: "Emerald Clinic", primary: "#047857", accent: "#10b981" },
  { name: "Royal Slate", primary: "#1e293b", accent: "#d97706" },
  { name: "Pharmacy Gold", primary: "#b45309", accent: "#f59e0b" },
  { name: "Crimson Care", primary: "#9f1239", accent: "#f43f5e" },
  { name: "Indigo Pro", primary: "#3730a3", accent: "#6366f1" },
  { name: "Teal Health", primary: "#0f766e", accent: "#14b8a6" },
  { name: "Mono Black", primary: "#111827", accent: "#4b5563" },
];

export const PAPER_OPTIONS: readonly { id: PaperSize; label: string; widthCss: string }[] = [
  { id: "A4", label: "A4 Standard (210mm)", widthCss: "210mm" },
  { id: "A5", label: "A5 Half-Page (148mm)", widthCss: "148mm" },
  { id: "dot-80", label: "Dot-Matrix 80-Col (203mm)", widthCss: "203mm" },
  { id: "dot-a5", label: "Dot-Matrix Half (148mm)", widthCss: "148mm" },
  { id: "thermal-80", label: "Thermal Roll 80mm (3\")", widthCss: "80mm" },
  { id: "thermal-58", label: "Thermal Roll 58mm (2\")", widthCss: "58mm" },
];

export interface ExtendedSaleItem {
  id: number;
  sale_id: number;
  product_id: number | null;
  product_name: string;
  imei: string | null;
  barcode: string | null;
  item_gst_percent: number | null;
  quantity: number;
  tablets_per_strip?: number | null;
  unit_price: number;
  total_price: number;
  batch_no?: string | null;
  expiry_date?: string | null;
}

export const SAMPLE_INVOICE_DATA: InvoiceData = {
  shop: {
    name: "Mediverse Care Pharmacy",
    address: "14, MG Road, Near City Hospital, Pune - 411001",
    phone: "+91 98765 43210",
  },
  sale: {
    id: 1001,
    invoice_no: "INV-2026-0148",
    sale_date: "2026-12-06T11:30:00",
    customer_name: "Rajesh Sharma",
    customer_phone: "9820011223",
    doctor_name: "Dr. A. K. Deshmukh",
    doctor_reg_no: "MMC-45821",
    subtotal: 850.0,
    discount: 42.5,
    discount_type: "percent",
    discount_value: 5,
    gst_percent: 12,
    gst_amount: 96.9,
    grand_total: 904.4,
    payment_mode: "UPI",
    status: "paid",
    amount_paid: 904.4,
    notes: "Take after meals",
  },
  items: [
    {
      id: 1,
      sale_id: 1001,
      product_id: 10,
      product_name: "Augmentin 625 Duo Tab (10s)",
      imei: null,
      barcode: "89012345001",
      item_gst_percent: 12,
      quantity: 2,
      unit_price: 220.0,
      total_price: 440.0,
      batch_no: "AUG26B",
      expiry_date: "2027-09-01",
    } as ExtendedSaleItem,
    {
      id: 2,
      sale_id: 1001,
      product_id: 11,
      product_name: "Pan-D Capsule (15s)",
      imei: null,
      barcode: "89012345002",
      item_gst_percent: 12,
      quantity: 1,
      unit_price: 210.0,
      total_price: 210.0,
      batch_no: "PND91C",
      expiry_date: "2028-02-01",
    } as ExtendedSaleItem,
    {
      id: 3,
      sale_id: 1001,
      product_id: 12,
      product_name: "Dolo 650mg Tab (15s)",
      imei: null,
      barcode: "89012345003",
      item_gst_percent: 12,
      quantity: 4,
      unit_price: 50.0,
      total_price: 200.0,
      batch_no: "DL65X",
      expiry_date: "2027-11-01",
    } as ExtendedSaleItem,
  ],
  payments: [
    {
      id: 1,
      sale_id: 1001,
      amount: 904.4,
      mode: "UPI",
      note: "GPay",
      paid_at: "2026-12-06 11:31",
    },
  ],
  total_paid: 904.4,
  balance: 0,
};

const ONES = [
  "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
  "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
  "Seventeen", "Eighteen", "Nineteen",
];
const TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];

function twoDigits(n: number): string {
  if (n < 20) return ONES[n] ?? "";
  return `${TENS[Math.floor(n / 10)] ?? ""}${n % 10 ? " " + (ONES[n % 10] ?? "") : ""}`.trim();
}

function threeDigits(n: number): string {
  if (n < 100) return twoDigits(n);
  const rem = n % 100;
  return `${ONES[Math.floor(n / 100)] ?? ""} Hundred${rem ? " " + twoDigits(rem) : ""}`.trim();
}

export function amountInWords(amount: number): string {
  const val = Math.round(Math.max(0, amount || 0) * 100) / 100;
  let rupees = Math.floor(val);
  const paise = Math.round((val - rupees) * 100);
  if (rupees === 0 && paise === 0) return "Rupees Zero Only";

  const parts: string[] = [];
  const crore = Math.floor(rupees / 10_000_000);
  rupees %= 10_000_000;
  const lakh = Math.floor(rupees / 100_000);
  rupees %= 100_000;
  const thousand = Math.floor(rupees / 1_000);
  rupees %= 1_000;

  if (crore) parts.push(`${threeDigits(crore)} Crore`);
  if (lakh) parts.push(`${twoDigits(lakh)} Lakh`);
  if (thousand) parts.push(`${twoDigits(thousand)} Thousand`);
  if (rupees) parts.push(threeDigits(rupees));

  let res = `Rupees ${parts.length ? parts.join(" ") : "Zero"}`;
  if (paise) res += ` and ${twoDigits(paise)} Paise`;
  return `${res} Only`;
}
