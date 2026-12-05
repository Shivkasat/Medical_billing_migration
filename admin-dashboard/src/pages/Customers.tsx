import { useState } from "react";
import { Loaded, Msg, useLoad } from "../ui";
import { post } from "../lib/api";
import { canWrite, fmtDate } from "../lib/format";

interface Cust { id: string; name: string; email: string | null; phone: string | null; notes: string | null; created_at: string }
interface Page<T> { items: T[] }
interface Ten { id: string; store_id: string; name: string; created_at: string }

export default function Customers({ role, id }: { role: string; id: string | null }) {
  return id ? <Detail role={role} id={id} /> : <List role={role} />;
}

function List({ role }: { role: string }) {
  const [q, setQ] = useState(""), [name, setName] = useState(""), [email, setEmail] = useState(""), [phone, setPhone] = useState("");
  const [msg, setMsg] = useState<{ k: "ok" | "error"; t: string } | null>(null);
  const st = useLoad<Page<Cust>>(`/customers?limit=100${q ? `&q=${encodeURIComponent(q)}` : ""}`);
  async function add(e: React.FormEvent) {
    e.preventDefault();
    try { await post("/customers", { name, ...(email ? { email } : {}), ...(phone ? { phone } : {}) }); setMsg({ k: "ok", t: "Customer added." }); setName(""); setEmail(""); setPhone(""); st.reload(); } catch (x) { setMsg({ k: "error", t: (x as Error).message }); }
  }
  return (
    <>
      <h2>Customers</h2>
      <div className="row"><input placeholder="Search name, e-mail, phone" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      <div className="card"><Loaded state={st}>{(d) => (
        <table><thead><tr><th>Name</th><th>E-mail</th><th>Phone</th><th>Added</th></tr></thead>
          <tbody>{d.items.map((c) => <tr key={c.id}><td><a href={`#/customers/${c.id}`}>{c.name}</a></td><td>{c.email ?? "-"}</td><td>{c.phone ?? "-"}</td><td>{fmtDate(c.created_at)}</td></tr>)}</tbody></table>
      )}</Loaded></div>
      {canWrite(role, "support") && (
        <form className="card" onSubmit={add}>
          <h3>Add a customer</h3>
          {msg && <Msg kind={msg.k}>{msg.t}</Msg>}
          <div className="row"><input placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} required /><input placeholder="E-mail" value={email} onChange={(e) => setEmail(e.target.value)} /><input placeholder="Phone" value={phone} onChange={(e) => setPhone(e.target.value)} /><button>Add</button></div>
        </form>
      )}
    </>
  );
}

function Detail({ role, id }: { role: string; id: string }) {
  const c = useLoad<Cust & { tenants: Ten[] }>(`/customers/${id}`);
  const [name, setName] = useState(""), [msg, setMsg] = useState<{ k: "ok" | "error"; t: string } | null>(null);
  async function addShop(e: React.FormEvent) {
    e.preventDefault();
    try { await post("/tenants", { customer_id: id, name }); setName(""); setMsg({ k: "ok", t: "Shop added." }); c.reload(); } catch (x) { setMsg({ k: "error", t: (x as Error).message }); }
  }
  return (
    <>
      <p><a href="#/customers">&larr; Customers</a></p>
      <Loaded state={c}>{(d) => (
        <>
          <div className="card"><h2>{d.name}</h2><p className="muted">{d.email ?? "no e-mail"} · {d.phone ?? "no phone"} · added {fmtDate(d.created_at)}</p>{d.notes && <p>{d.notes}</p>}</div>
          <div className="card"><h3>Shops</h3>
            <table><thead><tr><th>Store ID</th><th>Name</th><th>Added</th></tr></thead><tbody>{d.tenants.map((x) => <tr key={x.id}><td>{x.store_id}</td><td>{x.name}</td><td>{fmtDate(x.created_at)}</td></tr>)}</tbody></table>
            {d.tenants.length === 0 && <p className="muted">No shop yet.</p>}
          </div>
        </>
      )}</Loaded>
      {canWrite(role, "support") && (
        <form className="card" onSubmit={addShop}><h3>Add a shop</h3>{msg && <Msg kind={msg.k}>{msg.t}</Msg>}<div className="row"><input placeholder="Shop name" value={name} onChange={(e) => setName(e.target.value)} required /><button>Add shop</button></div></form>
      )}
    </>
  );
}
