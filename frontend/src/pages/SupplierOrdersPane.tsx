import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { useBranch } from "../branch/BranchContext";
import { api, errorMessage } from "../lib/api";
import { fmtDT } from "../lib/format";
import { useProductsAll, useSuppliersAll } from "../lib/queries";
import Modal from "../ui/Modal";

interface OrderLine {
  product_id: number;
  name: string;
  quantity: number;
  received: number;
}

interface Order {
  id: number;
  branch_id: number;
  supplier_name: string;
  ordered_at: string;
  status: string;
  lines: OrderLine[];
}

const URL = "/api/purchase-bills/supplier-orders";

export default function SupplierOrdersPane() {
  const { can } = useAuth();
  const { active, isAll } = useBranch();
  const client = useQueryClient();
  const products = useProductsAll();
  const suppliers = useSuppliersAll();
  const orders = useQuery({ queryKey: ["purchases", "supplier-orders", isAll ? "all" : active?.id], queryFn: () => api.get<{ orders: Order[] }>(URL) });
  const [supplier, setSupplier] = useState("");
  const [search, setSearch] = useState("");
  const [onlyLow, setOnlyLow] = useState(true);
  const [items, setItems] = useState<Record<number, string>>({});
  const [opened, setOpened] = useState<number>();
  const order = orders.data?.orders.find((item) => item.id === opened);
  const mayWrite = can("purchase.create") && !!active && !isAll;
  const create = useMutation({
    mutationFn: () => api.post<Order>(URL, {
      supplier_id: Number(supplier),
      lines: Object.entries(items).map(([id, quantity]) => ({ product_id: Number(id), quantity: Number(quantity) })),
    }),
    onSuccess: (created) => {
      setItems({});
      setOpened(created.id);
      void client.invalidateQueries({ queryKey: ["purchases", "supplier-orders"] });
    },
  });
  const term = search.trim().toLowerCase();
  const matching = (products.data?.products ?? []).filter((p) =>
    (p.id in items || ((!onlyLow || p.stock_qty < (p.low_stock_threshold ?? 5)) && p.name.toLowerCase().includes(term))) &&
    (!supplier || !p.supplier_id || p.supplier_id === Number(supplier)));

  function submit(e: FormEvent) {
    e.preventDefault();
    create.mutate();
  }

  return (
    <>
      {mayWrite && (
        <form className="card-s p-3 mb-3" onSubmit={submit}>
          <h6 className="fw-bold">New supplier order</h6>
          <div className="d-flex flex-wrap gap-2 mb-3 align-items-center">
            <select className="form-select w-auto" aria-label="Stockist" required value={supplier} onChange={(e) => { setSupplier(e.target.value); setItems({}); }}>
              <option value="">Select stockist</option>
              {suppliers.data?.suppliers.map((s) => <option key={s.id} value={s.id}>{s.agency_name}</option>)}
            </select>
            <input className="form-control w-auto" aria-label="Find medicine" placeholder="Find medicine" value={search} onChange={(e) => setSearch(e.target.value)} />
            <label className="form-check">
              <input className="form-check-input" type="checkbox" checked={onlyLow} onChange={(e) => setOnlyLow(e.target.checked)} />
              <span className="form-check-label">Low stock only</span>
            </label>
          </div>
          {matching.length ? (
            <div className="table-responsive">
              <table className="table table-sm align-middle">
                <thead><tr><th>Medicine</th><th>Stock</th><th>Order quantity</th></tr></thead>
                <tbody>{matching.map((p) => (
                  <tr key={p.id}>
                    <td><label className="d-flex align-items-center gap-2">
                      <input className="form-check-input" type="checkbox" checked={p.id in items} onChange={(e) => {
                        const checked = e.target.checked;
                        setItems((current) => {
                          const next = { ...current };
                          if (checked) next[p.id] = String(Math.max(1, (p.low_stock_threshold ?? 5) - p.stock_qty));
                          else delete next[p.id];
                          return next;
                        });
                      }} />{p.name}
                    </label></td>
                    <td>{p.stock_qty}</td>
                    <td>{p.id in items && <input type="number" className="form-control form-control-sm w-auto" aria-label={`Order quantity for ${p.name}`}
                      min={1} max={1000000} required value={items[p.id]} onChange={(e) => setItems({ ...items, [p.id]: e.target.value })} />}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : <p className="text-muted">No matching medicines.</p>}
          {create.error && <div className="alert alert-danger" role="alert">{errorMessage(create.error)}</div>}
          <button type="submit" className="btn btn-brand" disabled={!supplier || !Object.keys(items).length || create.isPending}>Create order</button>
        </form>
      )}
      <div className="card-s p-3">
        <h6 className="fw-bold">Supplier orders</h6>
        {orders.error && <div className="alert alert-danger" role="alert">{errorMessage(orders.error)}</div>}
        {orders.isPending && <p className="text-muted">Loading orders…</p>}
        {orders.data?.orders.length === 0 && <p className="text-muted mb-0">No supplier orders yet.</p>}
        {!!orders.data?.orders.length && (
          <div className="table-responsive">
            <table className="table align-middle mb-0">
              <thead><tr><th>Order</th><th>Stockist</th><th>Date</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>{orders.data.orders.map((item) => (
                <tr key={item.id}>
                  <td>PO-{item.id}</td><td>{item.supplier_name}</td><td>{fmtDT(item.ordered_at)}</td><td>{item.status}</td>
                  <td><button type="button" className="btn btn-sm btn-outline-primary" onClick={() => setOpened(item.id)}>View</button></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </div>
      {order && <OrderModal key={`${order.id}-${order.lines.map((line) => line.received).join("-")}`} order={order}
        mayWrite={mayWrite && active?.id === order.branch_id} onClose={() => setOpened(undefined)}
        onSaved={() => client.invalidateQueries({ queryKey: ["purchases", "supplier-orders"] })} />}
    </>
  );
}

function OrderModal({ order, mayWrite, onClose, onSaved }: {
  order: Order; mayWrite: boolean; onClose: () => void; onSaved: () => Promise<void>;
}) {
  const previous = Object.fromEntries(order.lines.map((line) => [line.product_id, line.received]));
  const [received, setReceived] = useState<Record<number, string>>(() =>
    Object.fromEntries(order.lines.map((line) => [line.product_id, String(line.received)])));
  const update = useMutation({
    mutationFn: () => api.put(`${URL}/${order.id}/receipt`, {
      previous, received: Object.fromEntries(Object.entries(received).map(([id, qty]) => [id, Number(qty)])),
    }),
    onSuccess: onSaved,
    onError: () => void onSaved(),
  });
  const message = [`Purchase order PO-${order.id}`, ...order.lines.map((line) => `${line.name}: ${line.quantity}`)].join("\n");
  return (
    <Modal title={`Purchase order PO-${order.id}`} size="lg" onClose={onClose} footer={<div className="no-print d-flex gap-2">
      <button type="button" className="btn btn-secondary" onClick={onClose}>Close</button>
      <a className="btn btn-outline-success" target="_blank" rel="noreferrer" href={`https://wa.me/?text=${encodeURIComponent(message)}`}>WhatsApp</a>
      <button type="button" className="btn btn-brand" onClick={() => window.print()}>Print / PDF</button>
    </div>}>
      <div className="modal-body">
        <div id="printArea">
          <h6>PO-{order.id} · {order.supplier_name}</h6>
          <div>{fmtDT(order.ordered_at)}</div>
          <table className="table align-middle">
            <thead><tr><th>Medicine</th><th>Ordered</th><th className="no-print">Received</th><th className="no-print">Pending</th></tr></thead>
            <tbody>{order.lines.map((line) => (
              <tr key={line.product_id}><td>{line.name}</td><td>{line.quantity}</td><td className="no-print">{line.received}</td>
                <td className="no-print">{line.quantity - line.received}</td></tr>
            ))}</tbody>
          </table>
        </div>
        {mayWrite && <form onSubmit={(e) => { e.preventDefault(); update.mutate(); }}>
          <p className="small text-muted">Record total received against this order. Use Bill Entry to book the supplier invoice and add stock.</p>
          <div className="d-flex flex-wrap gap-2 mb-2">
            {order.lines.map((line) => <label className="small" key={line.product_id}>{line.name}
              <input className="form-control form-control-sm" type="number" min={0} max={line.quantity} required value={received[line.product_id]}
                onChange={(e) => setReceived({ ...received, [line.product_id]: e.target.value })} />
            </label>)}
          </div>
          {update.error && <div className="alert alert-danger" role="alert">{errorMessage(update.error)}</div>}
          <button type="submit" className="btn btn-outline-primary" disabled={update.isPending}>Save received quantities</button>
        </form>}
      </div>
    </Modal>
  );
}
