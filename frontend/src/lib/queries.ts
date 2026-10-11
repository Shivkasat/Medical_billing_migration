import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

// Shared, cached lists (the legacy page kept them in the globals `suppliersCache` / `productsCache`).
// Screens that change data invalidate the key prefix (["suppliers"], ["products"]) — the legacy "cache = []".

export interface Supplier {
  id: number;
  agency_name: string;
  contact_person: string | null;
  mobile: string | null;
  address: string | null;
  gst_number: string | null;
  notes: string | null;
  created_at: string | null;
}

export interface Product {
  id: number;
  name: string;
  brand: string | null;
  category: string | null;
  imei: string | null;
  barcode: string | null;
  warranty_months: number | null;
  purchase_price: number | null;
  selling_price: number | null;
  stock_qty: number;
  gst_percent: number | null;
  low_stock_threshold: number | null;
  supplier_id: number | null;
  created_at: string | null;
}

export const suppliersAllKey = ["suppliers", "list", ""] as const;
export const productsAllKey = ["products", "list", ""] as const;

export function useSuppliersAll() {
  return useQuery({ queryKey: suppliersAllKey, queryFn: () => api.get<{ suppliers: Supplier[] }>("/api/suppliers") });
}

export function useProductsAll() {
  return useQuery({ queryKey: productsAllKey, queryFn: () => api.get<{ products: Product[] }>("/api/products") });
}
