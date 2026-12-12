import { useState } from "react";
import { createPortal } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import { InvoiceRenderer } from "../invoice/InvoiceRenderer";
import { DEFAULT_INVOICE_CONFIG, PAPER_OPTIONS, type InvoiceTemplateConfig, type InvoiceTemplateMeta, type PaperSize } from "../invoice/types";
import { api, errorMessage } from "../lib/api";
import type { InvoiceData, SaleRow } from "../lib/sales";
import Modal from "./Modal";
import "./invoice-print.css";

const PAGE_SIZE: Partial<Record<PaperSize, string>> = { A4: "A4", A5: "A5", "dot-a5": "A5" };

export default function InvoicePrintModal({ bills, onClose }: {
  bills: Pick<SaleRow, "id" | "invoice_no">[];
  onClose: () => void;
}) {
  const [template, setTemplate] = useState<InvoiceTemplateMeta>();
  const [paper, setPaper] = useState<PaperSize>();
  const [previewIndex, setPreviewIndex] = useState(0);
  const templates = useQuery({
    queryKey: ["invoice-templates", "config"],
    queryFn: () => api.get<{ config: InvoiceTemplateConfig; templates: InvoiceTemplateMeta[] }>("/api/invoice-templates/config"),
  });
  const invoices = useQuery({
    queryKey: ["sales", "print-details", bills.map((bill) => bill.id)],
    retry: false,
    queryFn: async ({ signal }) => {
      const result: InvoiceData[] = [];
      for (let offset = 0; offset < bills.length; offset += 6) {
        signal.throwIfAborted();
        const batch = await Promise.all(bills.slice(offset, offset + 6).map(async ({ id, invoice_no }) => {
          try {
            return await api.get<InvoiceData>(`/api/sales/${id}`);
          } catch (error) {
            throw new Error(`Could not load ${invoice_no}. ${errorMessage(error)}`);
          }
        }));
        result.push(...batch);
      }
      return result;
    },
  });
  const config = {
    ...DEFAULT_INVOICE_CONFIG,
    ...templates.data?.config,
    ...(template && { template_id: template.id }),
    ...(paper && { paper_size: paper }),
  };
  const ready = invoices.isSuccess && templates.isSuccess;
  const pageSize = PAGE_SIZE[config.paper_size] ?? "auto";
  const error = invoices.error ?? templates.error;

  return (
    <Modal title={bills.length === 1 ? `Print ${bills[0].invoice_no}` : `Print ${bills.length} invoices`} size="lg" onClose={onClose} footer={
      <>
        <button type="button" className="btn btn-secondary" onClick={onClose}>Close</button>
        <button type="button" className="btn btn-brand" disabled={!ready} onClick={() => window.print()}>Print {bills.length > 1 ? `all ${bills.length}` : "invoice"}</button>
      </>
    }>
      <div className="modal-body">
        {error && (
          <div className="alert alert-danger" role="alert">
            {errorMessage(error)}
            <button type="button" className="btn btn-sm btn-outline-danger ms-2" onClick={() => {
              if (invoices.isError) void invoices.refetch();
              if (templates.isError) void templates.refetch();
            }}>Retry</button>
          </div>
        )}
        {!ready && !error && <div className="text-muted text-center py-3">Preparing invoices…</div>}
        {ready && (
          <>
            <div className="d-flex flex-wrap gap-2 align-items-end mb-3">
              <label className="small">
                Template
                <select className="form-select form-select-sm" value={config.template_id} onChange={(e) => {
                  const picked = templates.data.templates.find((item) => item.id === e.target.value);
                  setTemplate(picked);
                  setPaper(picked?.paper_default);
                }}>
                  {templates.data.templates.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                </select>
              </label>
              <label className="small">
                Paper
                <select className="form-select form-select-sm" value={config.paper_size} onChange={(e) => setPaper(e.target.value as PaperSize)}>
                  {PAPER_OPTIONS.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
                </select>
              </label>
              {bills.length > 1 && (
                <label className="small">
                  Preview invoice
                  <select className="form-select form-select-sm" value={previewIndex} onChange={(e) => setPreviewIndex(Number(e.target.value))}>
                    {bills.map((bill, index) => <option key={bill.id} value={index}>{bill.invoice_no}</option>)}
                  </select>
                </label>
              )}
            </div>
            <InvoiceRenderer data={invoices.data[previewIndex]} config={config} />
            {createPortal(
              <div className="invoice-print-document" aria-hidden="true">
                <style>{`@media print { @page medverse-invoice { size: ${pageSize}; } }`}</style>
                {invoices.data.map((invoice) => (
                  <div className="invoice-print-page" key={invoice.sale.id}><InvoiceRenderer data={invoice} config={config} /></div>
                ))}
              </div>,
              document.body,
            )}
          </>
        )}
      </div>
    </Modal>
  );
}
