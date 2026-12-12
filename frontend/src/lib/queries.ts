import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { Customer } from "./sales";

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
  // medical fields (the API sends them; the Bill Entry screen reads them, never shows hsn_code)
  hsn_code?: string | null;
  pack_size?: string | null;
  shelf_location?: string | null;
  tablets_per_strip?: number | null;
  mfg_code?: string | null;
}

// Config section: manufacturers lookup (backend routers/manufacturers.py). `code` is always stored UPPER-case.
export interface Manufacturer {
  id: number;
  code: string;
  name: string;
  contact_person: string | null;
  mobile: string | null;
  address: string | null;
  gst_number: string | null;
  notes: string | null;
  created_at: string | null;
}

export const manufacturersAllKey = ["manufacturers", "list", ""] as const;

export function useManufacturersAll() {
  return useQuery({ queryKey: manufacturersAllKey, queryFn: () => api.get<{ manufacturers: Manufacturer[] }>("/api/manufacturers") });
}

// Config section (D34): doctors (routers/doctors.py) and the merged customer list (routers/customer_records.py).
export interface Doctor {
  id: number;
  name: string;
  registration_no: string | null;
  mobile: string | null;
  address: string | null;
  notes: string | null;
  created_at: string | null;
}

export const doctorsAllKey = ["doctors", "list", ""] as const;
export const mergedCustomersKey = ["customers", "merged"] as const;

export function useDoctorsAll() {
  return useQuery({ queryKey: doctorsAllKey, queryFn: () => api.get<{ doctors: Doctor[] }>("/api/doctors") });
}

// Saved customers + customers made by bills, one list (fold by phone, see backend). Same list feeds Ledger, Config and Billing type-ahead.
export function useMergedCustomers() {
  return useQuery({ queryKey: mergedCustomersKey, queryFn: () => api.get<{ customers: Customer[] }>("/api/customers/merged") });
}

// Category master list (Config -> Categories). Feeds the searchable Category dropdown on medicine forms.
export interface CategoryRow { id: number | null; name: string; count: number }
export function useCategories() {
  return useQuery({ queryKey: ["categories"], queryFn: () => api.get<{ categories: CategoryRow[] }>("/api/categories") });
}

export const suppliersAllKey = ["suppliers", "list", ""] as const;
export const productsAllKey = ["products", "list", ""] as const;

export function useSuppliersAll() {
  return useQuery({ queryKey: suppliersAllKey, queryFn: () => api.get<{ suppliers: Supplier[] }>("/api/suppliers") });
}

export function useProductsAll() {
  return useQuery({ queryKey: productsAllKey, queryFn: () => api.get<{ products: Product[] }>("/api/products") });
}

// Employees & Roles (Steps 5a / 5b; screens in pages/EmployeesPage.tsx + pages/RolesPane.tsx). The legacy Flask pages had no
// shared cache — the employee form simply re-rendered the roles — so the roles list is cached here because both panes use it.
export interface Role {
  id: number;
  name: string;
  is_system: boolean;
  user_count: number;
  created_at: string | null;
}

export interface Employee {
  id: number;
  name: string;
  username: string;
  mobile: string | null;
  role_id: number;
  role_name: string | null;
  is_owner: boolean;
  status: string; // "active" | "inactive"
  notes: string | null;
  created_at: string | null;
  last_login_at: string | null;
}

export const rolesKey = ["roles", "list"] as const;

export function useRoles(enabled = true) {
  return useQuery({ queryKey: rolesKey, queryFn: () => api.get<{ roles: Role[] }>("/api/roles"), enabled });
}
