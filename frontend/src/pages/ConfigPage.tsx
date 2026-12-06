import { lazy, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";

// Config section (Phase 2 / F-a + D34): one screen, five pills - Manufacturers, Stockists (the old Suppliers screen), Medicines, Customers, Doctors.
// Each pill is shown only to a user who may see it: Manufacturers + Medicines need `inventory.view`, Stockists `supplier.view`
// Customers `customer.view`, Doctors `doctor.view` (the Config tab itself shows for any of them - lib/nav.ts). `/config?tab=stockists` opens a pill directly (the /suppliers redirect).
const ManufacturersPane = lazy(() => import("./ManufacturersPane"));
const StockistsPane = lazy(() => import("./StockistsPane"));
const MedicinesPane = lazy(() => import("./MedicinesPane"));
const CustomersPane = lazy(() => import("./CustomersPane"));
const DoctorsPane = lazy(() => import("./DoctorsPane"));
const WhatsAppPane = lazy(() => import("./WhatsAppPane"));
const CategoriesPane = lazy(() => import("./CategoriesPane"));
const InvoiceTemplatesPane = lazy(() => import("./InvoiceTemplatesPane"));

type Pane = "manufacturers" | "stockists" | "medicines" | "customers" | "doctors" | "categories" | "whatsapp" | "invoice-templates";

const PANES: readonly { id: Pane; label: string; perm: string }[] = [
  { id: "manufacturers", label: "Manufacturers", perm: "inventory.view" },
  { id: "stockists", label: "Stockists", perm: "supplier.view" },
  { id: "medicines", label: "Medicines", perm: "inventory.view" },
  { id: "categories", label: "Categories", perm: "inventory.view" },   // category list for medicines + website pictures
  { id: "customers", label: "Customers", perm: "customer.view" },   // D34
  { id: "doctors", label: "Doctors", perm: "doctor.view" },   // D34
  { id: "whatsapp", label: "WhatsApp", perm: "whatsapp.view" },   // WhatsApp enquiry bot (routers/whatsapp.py)
  { id: "invoice-templates", label: "Invoice Templates", perm: "settings.view" },
];

export default function ConfigPage() {
  const { can } = useAuth();
  const [params] = useSearchParams();
  const visible = PANES.filter((p) => can(p.perm));
  const wanted = params.get("tab");
  const [pane, setPane] = useState<Pane | null>(() => (PANES.find((p) => p.id === wanted && can(p.perm))?.id ?? null));
  const current = visible.find((p) => p.id === pane) ?? visible[0];

  if (!current) return <div className="alert alert-warning">Access Denied</div>;

  return (
    <>
      <ul className="nav nav-pills mb-3 flex-wrap gap-1">
        {visible.map((p) => (
          <li className="nav-item" key={p.id}>
            <button type="button" className={`nav-link${current.id === p.id ? " active" : ""}`} onClick={() => setPane(p.id)}>
              {p.label}
            </button>
          </li>
        ))}
      </ul>
      {current.id === "manufacturers" && <ManufacturersPane />}
      {current.id === "stockists" && <StockistsPane />}
      {current.id === "medicines" && <MedicinesPane />}
      {current.id === "customers" && <CustomersPane />}
      {current.id === "doctors" && <DoctorsPane />}
      {current.id === "categories" && <CategoriesPane />}
      {current.id === "whatsapp" && <WhatsAppPane />}
      {current.id === "invoice-templates" && <InvoiceTemplatesPane />}
    </>
  );
}
