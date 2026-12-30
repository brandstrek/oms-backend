import { Pencil, Plus, Printer, X } from "lucide-react";
import { useState } from "react";
import { ApiError, post, type Row } from "../api";
import { ActionButton, ActionForm } from "../form";
import { day, money, plural, time } from "../format";
import { Pager, SearchBox, Table, useQuery } from "../table";
import { Avatar, Badge, Button, ButtonLink, cx, Empty, FileLink, Head, Loaded, Modal, Person, Photo, Section, Stats, Tabs, toast, Word } from "../ui";
import { Page, useNew, usePage } from "./common";

const Item = ({ p, detail }: { p: Row; detail?: string }) => <Person lead={<Photo src={p.image} />} name={p.title} detail={detail ?? p.slug} />;

function Upload({ add }: { add: (url: string) => void }) {
  const [busy, setBusy] = useState(false);
  const send = async (files: FileList) => {
    setBusy(true);
    try {
      for (const file of files) { const body = new FormData(); body.append("file", file); add((await post("upload", body)).url); }
      toast("Photos added. Save the product to publish them.");
    } catch (e) { toast(e instanceof ApiError ? e.message : "The upload failed.", false); }
    setBusy(false);
  };
  return <label className={cx("mb-5 flex cursor-pointer flex-col items-center rounded-md border border-dashed border-line-strong bg-raised px-4 py-6 text-center hover:bg-subtle focus-within:outline-2 focus-within:outline-accent", busy && "opacity-50")}><span className="font-medium">{busy ? "Uploading…" : "Add photos"}</span><span className="text-sm text-ink-soft">JPEG, PNG or WebP, up to 8 MB each</span>
    <input type="file" multiple disabled={busy} accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={(e) => { if (e.target.files?.length) void send(e.target.files); e.target.value = ""; }} /></label>;
}
function Editor({ d }: { d: Row }) {
  const p = d.product as Row | null;
  const { change } = useQuery();
  const hidden = { revision: p?.revision ?? 0, previous_stock: p?.stock.available ?? 0, ...(p && { slug: p.slug }) };
  return <><Head title={p?.title ?? "New product"} crumbs={[{ title: "Inventory" }, { title: "Products", to: "/products" }]} sub={p?.slug}>{p && <FileLink size="md" href={`/document/barcode/${p.slug}/`}><Printer />Barcode</FileLink>}</Head>
    <div className="panel max-w-4xl p-5 sm:p-6"><ActionForm key={`${p?.slug}-${p?.revision}`} name="product" hidden={hidden} defaults={d.initial} onDone={() => { if (!p) change({ new: "" }); }}>{(set) => <Upload add={(url) => set("images", (old) => `${old.trim()}\n${url}`.trim())} />}</ActionForm></div></>;
}
export function Products() {
  const from = usePage("products"), { change } = useQuery();
  if (from.data?.editing) return <Editor d={from.data} />;
  return <><Head title="Products" sub={from.data && plural(from.data.page.total, "product")}><ButtonLink look="primary" size="md" to="/products?new=1"><Plus />Add product</ButtonLink></Head><Loaded from={from}>{(d) => <>
    <Tabs label="View" value={d.view} onChange={(k) => change({ view: k })} options={[["", "Active"], ["low", "Low stock"], ["archived", "Archived"]]} />
    <Table name="products" label="Products" rows={d.page.rows} paged={d.page} id={(p) => p.slug} onOpen={(p) => change({ edit: p.slug, view: "", q: "" })} openLabel={(p) => `Edit ${p.title}`} filters={<SearchBox placeholder="Search name or SKU" />} empty={["No products match this view"]} columns={[
      { key: "product", label: "Product", cell: (p) => <Item p={p} detail={undefined} /> }, { key: "sku", label: "SKU", cell: (p) => p.slug }, { key: "price", label: "Price", num: true, cell: (p) => money(p.price) }, { key: "mrp", label: "MRP", num: true, cell: (p) => money(p.mrp) },
      { key: "stock", label: "Stock", num: true, cell: (p) => (p.stock.available <= p.stock.low_at ? <Badge tone={p.stock.available ? "warn" : "bad"}>{p.stock.available}</Badge> : p.stock.available) }]}
      actions={(p) => <><Button onClick={() => change({ edit: p.slug, view: "", q: "" })}><Pencil />Edit</Button><ActionButton name="archive" label={p.archived ? "Restore" : "Archive"} hidden={{ slug: p.slug, revision: p.revision, archived: p.archived ? "no" : "yes" }} /></>} /></>}</Loaded></>;
}
export const Warehouse = () => <Page name="warehouse" title="Warehouse" sub={(d) => (d.locations.length ? `Bins: ${d.locations.map((l: Row) => l.name).join(", ")}` : "Only Receiving exists. Add a bin to start.")} tools={() => <><ActionButton name="location" size="md" icon={<Plus />} /><ActionButton name="transfer" size="md" look="primary" /></>}>{(d) =>
  <Table name="warehouse" label="Stock by bin" rows={d.page.rows} paged={d.page} id={(s) => s.product.slug} empty={["No stock yet"]} columns={[{ key: "product", label: "Product", cell: (s) => <Item p={s.product} /> }, { key: "available", label: "Available", num: true, cell: (s) => s.available }, { key: "damaged", label: "Damaged", num: true, cell: (s) => s.damaged }, { key: "bins", label: "Bins", cell: (s) => <span className="inline-flex flex-wrap gap-1">{s.places.map(([n, q]: [string, number]) => <Badge key={n}>{n} · {q}</Badge>)}</span> }]}
    actions={(s) => <><ActionButton name="transfer" label="Move" hidden={{ slug: s.product.slug }} title={`Move ${s.product.title}`} /><FileLink href={`/document/barcode/${s.product.slug}/`}><Printer />Barcode</FileLink></>} />}</Page>;

export function Movements() {
  const { change } = useQuery();
  return <Page name="movements" title="Stock history" sub="Every change of stock, with its reason and person">{(d) => { const s = d.selected; return <div className="board">
    <Section title="Correct stock" className="mb-4"><div className="flex flex-wrap items-center gap-3"><select aria-label="Product to correct" value={s?.product.slug ?? ""} onChange={(e) => change({ sku: e.target.value })} className="h-9 max-w-full rounded-md border border-line-strong bg-raised px-3"><option value="">Choose a product</option>{d.products.map((p: Row) => <option key={p.slug} value={p.slug}>{p.title} · {p.stock.available}</option>)}</select>
      {s && <><p>{s.available} available, {s.damaged} damaged</p><ActionButton name="correct" size="md" hidden={{ slug: s.product.slug, previous: s.available }} title={`Correct ${s.product.title}`} /><ActionButton name="write_off" size="md" hidden={{ slug: s.product.slug }} title={`Damaged ${s.product.title}`} /></>}</div></Section>
    <Table name="movements" label="Stock history" rows={d.page.rows} paged={d.page} id={(m) => m.id} filters={<SearchBox placeholder="SKU, reason, reference" />} empty={["No movements"]} columns={[{ key: "product", label: "Product", cell: (m) => <Item p={m.product} /> }, { key: "time", label: "Time", cell: (m) => time(m.created_at) }, { key: "delta", label: "Change", num: true, cell: (m) => <Badge tone={m.delta > 0 ? "good" : "warn"}>{m.delta > 0 ? "+" : ""}{m.delta}</Badge> }, { key: "balance", label: "Balance", num: true, cell: (m) => m.balance }, { key: "reason", label: "Reason", cell: (m) => m.reason }, { key: "reference", label: "Reference", cell: (m) => m.reference }, { key: "actor", label: "Person", cell: (m) => m.actor }]} /></div>; }}</Page>;
}
export const Forecast = () => <Page name="forecast" title="Stock forecast" sub={(d) => `Sales of the last ${plural(d.initial.days, "day")} decide how much to order.`} tools={(d) => <ActionButton name="rules" label="Edit rules" size="md" icon={<Pencil />} defaults={d.initial} />}>{(d) =>
  <Table name="forecast" label="Forecast" rows={d.rows} id={(r) => r.product.slug} empty={["No active products"]} columns={[{ key: "product", label: "Product", cell: (r) => <Item p={r.product} /> }, { key: "sold", label: "Sold", num: true, cell: (r) => r.sold }, { key: "stock", label: "Stock", num: true, cell: (r) => r.stock }, { key: "inbound", label: "Incoming", num: true, cell: (r) => r.inbound }, { key: "cover", label: "Days left", num: true, cell: (r) => r.cover ?? "—" }, { key: "need", label: "Reorder", num: true, cell: (r) => (r.need ? <Badge tone="warn">{r.need}</Badge> : 0) }]} />}</Page>;

export const Suppliers = () => <Page name="suppliers" title="Suppliers" sub={(d) => plural(d.rows.length, "supplier")} tools={() => <ActionButton name="supplier" label="Add supplier" look="primary" size="md" icon={<Plus />} />}>{(d) =>
  <Table name="suppliers" label="Suppliers" rows={d.rows} id={(s) => s.id} empty={["No suppliers yet", "Add one to create purchase orders."]} columns={[{ key: "name", label: "Supplier", cell: (s) => <Person lead={<Avatar name={s.name} />} name={s.name} detail={s.contact} /> }, { key: "phone", label: "Phone", cell: (s) => s.phone }, { key: "email", label: "Email", cell: (s) => s.email }, { key: "state", label: "Status", cell: (s) => (s.active ? <Badge tone="good">Active</Badge> : <Badge>Archived</Badge>) }, { key: "owed", label: "Balance", num: true, cell: (s) => money(s.owed) }]}
    actions={(s) => <><ActionButton name="supplier" label="Edit" icon={<Pencil />} hidden={{ supplier_id: s.id }} defaults={s.initial} /><ActionButton name="supplier_active" label={s.active ? "Archive" : "Restore"} hidden={{ supplier_id: s.id, active: s.active ? "no" : "yes" }} /></>} />}</Page>;

/** Purchase lines as rows. The server form reads them as "SKU, quantity, cost". */
function NewPurchase({ d, onDone }: { d: Row; onDone: () => void }) {
  const [lines, setLines] = useState([{ slug: d.products[0]?.slug ?? "", quantity: "1", cost: "" }]);
  const edit = (i: number, k: string, v: string) => setLines(lines.map((x, n) => (n === i ? { ...x, [k]: v } : x)));
  const box = "h-9 min-w-0 rounded-md border border-line-strong bg-raised px-2";
  if (!d.suppliers.length) return <Empty title="Add an active supplier first" />;
  return <><fieldset className="mb-4 space-y-2"><legend className="mb-1.5 text-sm font-medium">Items</legend>{lines.map((x, i) => <div key={i} className="flex gap-2"><select aria-label={`Product ${i + 1}`} value={x.slug} onChange={(e) => edit(i, "slug", e.target.value)} className={cx(box, "flex-1")}>{d.products.map((p: Row) => <option key={p.slug} value={p.slug}>{p.title}</option>)}</select>
    <input aria-label={`Quantity ${i + 1}`} type="number" min={1} value={x.quantity} onChange={(e) => edit(i, "quantity", e.target.value)} className={cx(box, "w-20")} /><input aria-label={`Unit cost ${i + 1} in rupees`} type="number" min={1} placeholder="Cost ₹" value={x.cost} onChange={(e) => edit(i, "cost", e.target.value)} className={cx(box, "w-24")} />
    {lines.length > 1 && <Button look="ghost" size="icon" aria-label={`Remove item ${i + 1}`} onClick={() => setLines(lines.filter((_, n) => n !== i))}><X /></Button>}</div>)}
    <Button onClick={() => setLines([...lines, { ...lines[0], quantity: "1", cost: "" }])}><Plus />Add item</Button></fieldset>
    <ActionForm name="po" onDone={onDone} hidden={{ lines: lines.map((x) => `${x.slug}, ${x.quantity}, ${x.cost}`).join("\n") }} choices={{ supplier_id: d.suppliers.map((s: Row) => [s.id, s.name]) }} /></>;
}
export function Purchases() {
  const [fresh, setFresh] = useNew();
  return <Page name="purchases" title="Purchase orders" sub={(d) => plural(d.page.total, "purchase order")} tools={() => <Button look="primary" size="md" onClick={() => setFresh(true)}><Plus />Create purchase order</Button>}>{(d) => <>
    {fresh && <Modal title="Create purchase order" onClose={() => setFresh(false)}><NewPurchase d={d} onDone={() => setFresh(false)} /></Modal>}
    {!d.page.rows.length && <div className="panel"><Empty title="No purchase orders yet" /></div>}
    <div className="space-y-4">{d.page.rows.map((p: Row) => { const id = { purchase_id: p.id, version: p.version }; return <section key={p.id} aria-label={p.id} className="panel p-5"><div className="mb-3 flex flex-wrap items-center gap-3"><Person lead={<Avatar name={p.supplier.name} className="size-10 text-sm" />} name={p.supplier.name} detail={`${p.id} · Due ${day(p.due)}`} /><Word>{p.phase}</Word>
      <span className="ml-auto flex flex-wrap gap-2">{p.balance > 0 && <ActionButton name="po_pay" hidden={id} defaults={{ day: d.today }} sub={`Balance ${money(p.balance)}`} />}{p.phase === "Ordered" && !p.paid && <ActionButton name="po_cancel" hidden={id} />}</span></div>
      <Stats items={[{ label: "Total", value: money(p.total) }, { label: "Paid", value: money(p.paid) }, { label: "Balance", value: money(p.balance), tone: p.balance ? "warn" : undefined }]} />
      <ul className="divide-y">{p.lines.map((x: Row) => <li key={x.product.slug} className="flex flex-wrap items-center gap-3 py-2.5"><span className="min-w-0 flex-1"><Item p={x.product} detail={`${x.product.slug} · ${money(x.unit_cost)} each`} /></span><span className="tabular text-sm text-ink-soft">{x.received} / {x.quantity} received</span>{x.remaining > 0 && p.phase !== "Cancelled" && <ActionButton name="po_receive" look="primary" hidden={{ ...id, slug: x.product.slug }} defaults={{ count: x.remaining }} />}</li>)}
        {p.payments.map((y: Row) => <li key={y.id} className="flex flex-wrap items-center gap-3 py-2.5 text-sm"><span className="flex-1">{day(y.created_at)} · {y.memo}</span><span className="tabular">{money(y.amount)}</span>{y.reversible && <ActionButton name="po_reverse" hidden={{ payment_id: y.id }} />}</li>)}</ul></section>; })}</div><Pager page={d.page} /></>}</Page>;
}
