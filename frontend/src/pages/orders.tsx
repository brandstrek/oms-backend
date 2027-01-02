import { Bookmark, Camera, Copy, MessageCircle, Plus, Printer, Trash2, X } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, post, refresh, type Row } from "../api";
import { ActionButton, ActionForm, input, Labelled, Switch, useAction } from "../form";
import { count, money, plural, time } from "../format";
import { useSession } from "../session";
import { Dates, Filter, Pager, SearchBox, Table, useQuery } from "../table";
import { Avatar, Badge, Button, ButtonLink, buttonClass, cx, Empty, FileLink, Head, Loaded, Menu, MenuItem, MenuLabel, Modal, Note, Person, Photo, Section, Segmented, State, Tabs, toast } from "../ui";
import { courierColumns, orderColumns, Page, useOpenOrder, usePage } from "./common";

const Filters = ({ d }: { d: Row }) => <><SearchBox placeholder="Order, AWB, customer" /><Filter name="status" label="Status" options={d.statuses} /><Filter name="payment" label="Payment" options={[["cod", "COD"], ["prepaid", "Prepaid"]]} /><Filter name="purpose" label="Type" options={d.purposes} /><Filter name="courier" label="Courier" options={d.couriers.map((c: string) => [c, c])} /><Dates label="Order date" /></>;

function SavedFilters({ views }: { views: Row[] }) {
  const { params } = useQuery();
  const [, setNow] = useState(0);
  const [naming, setNaming] = useState(false);
  const clean = new URLSearchParams(params);
  ["order", "new", "page"].forEach((k) => clean.delete(k));
  const send = async (body: object) => { try { toast((await post("views", body)).message); setNaming(false); setNow((n) => n + 1); refresh(); } catch (e) { toast(e instanceof ApiError ? e.message : "The request failed.", false); } };
  return <><Menu label="Saved filters" className={buttonClass("secondary", "md")} trigger={<><Bookmark />Saved filters</>}><MenuLabel>Your filters</MenuLabel>
    {views.map((v) => <div key={v.id} className="flex"><MenuItem to={`/orders?${v.query}`}>{v.name}</MenuItem><button type="button" aria-label={`Delete filter ${v.name}`} className="rounded-sm p-2 text-ink-faint hover:bg-subtle hover:text-danger-ink" onClick={() => void send({ delete: v.id })}><Trash2 className="size-4" /></button></div>)}
    {!views.length && <p className="px-2 pb-2 text-sm text-ink-soft">None saved yet.</p>}
    {clean.size > 0 && <MenuItem onClick={() => setNaming(true)}><Plus />Save the current filter</MenuItem>}</Menu>
    {naming && <Modal title="Save filter" onClose={() => setNaming(false)}><form onSubmit={(e) => { e.preventDefault(); void send({ name: String(new FormData(e.currentTarget).get("name")), query: clean.toString() }); }}><Labelled label="Name">{(id) => <input id={id} name="name" required maxLength={40} autoFocus className={cx(input, "h-9")} />}</Labelled><div className="mt-4 flex justify-end"><Button type="submit" look="primary" size="md">Save filter</Button></div></form></Modal>}</>;
}

/** Orders with selection and bulk steps. */
/** A new order moves on from the list itself. */
const listColumns = orderColumns.map((c) => (c.key !== "next" ? c : { ...c, cell: (o: Row) => (o.fulfilment[0] === "verify"
  ? <span onClick={(e) => e.stopPropagation()}><ActionButton name="verify" look="primary" hidden={{ order_id: o.id }} /></span> : c.cell(o)) }));
function OrderList({ d, name }: { d: Row; name: string }) {
  const open = useOpenOrder();
  const [chosen, setChosen] = useState(new Set<string>());
  const [step, setStep] = useState("verify");
  const [asking, setAsking] = useState(false);
  const { run, busy } = useAction("bulk", () => setChosen(new Set()));
  const steps: [string, string][] = [["verify", "Move to shipping"], ...(d.connected ? [["book", "Book recommended courier"] as [string, string]] : []), ["dispatch", "Hand to courier"]];
  const shown = d.page.rows.map((o: Row) => o.id).join();
  useEffect(() => setChosen((old) => { const kept = [...old].filter((id) => shown.includes(id)); return kept.length === old.size ? old : new Set(kept); }), [shown]);
  const ids = [...chosen].join(",");
  return <>{chosen.size > 0 && <div className="panel mb-3 flex flex-wrap items-center gap-2 px-4 py-2.5"><b className="mr-auto font-medium">{plural(chosen.size, "order")} selected</b>
    <select aria-label="Bulk step" value={step} onChange={(e) => setStep(e.target.value)} className={cx(input, "h-8 w-auto")}>{steps.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>
    <Button look="primary" busy={busy} onClick={() => setAsking(true)}>Apply</Button><FileLink href={`/document/labels/${ids}/`}><Printer />Labels</FileLink><Button look="ghost" onClick={() => setChosen(new Set())}><X />Clear</Button></div>}
    {asking && <Modal title={steps.find(([k]) => k === step)![1]} onClose={() => setAsking(false)}><p>Apply this step to {plural(chosen.size, "order")}? One failure cancels the whole batch.</p><div className="mt-6 flex justify-end gap-2"><Button size="md" onClick={() => setAsking(false)}>Go back</Button><Button size="md" look="primary" onClick={() => { setAsking(false); void run({ ids, operation: step, revision: d.revision }); }}>Apply to {chosen.size}</Button></div></Modal>}
    <Table name={name} label="Orders" columns={listColumns} rows={d.page.rows} paged={d.page} id={(o) => o.id} onOpen={open} openLabel={(o) => o.reference} filters={<Filters d={d} />} selected={chosen} onSelect={setChosen} empty={["No orders match this view", "Change or clear the filters."]} /></>;
}
export function Orders() {
  const { forms } = useSession(), { change } = useQuery();
  return <Page name="orders" title="Orders" sub={(d) => plural(d.page.total, "order")} tools={(d) => <><SavedFilters views={d.views} />{forms.new_order && <ButtonLink look="primary" size="md" to="/new-order"><Plus />New order</ButtonLink>}</>}>{(d) => <>
    <Tabs label="Payment" value={d.view} onChange={(k) => change({ view: k })} options={[["", "Orders"], ["unpaid", <>Not paid <Badge>{count(d.unpaid)}</Badge></>]]} />
    <OrderList d={d} name="orders" /></>}</Page>;
}
export const Shipping = () => <Page name="shipping" title="Shipping" sub="Orders from packing to delivery" tools={(d) => d.connected && <ActionButton size="md" name="sync_tracking" />}>{(d) => <OrderList d={d} name="shipping" />}</Page>;

export function Risk() {
  const open = useOpenOrder();
  return <Page name="risk" title="COD review" sub={(d) => `Flags are advice and never block an order. High COD starts at ${money(d.high)}.`}>{(d) =>
    <Table name="risk" label="Orders to review" rows={d.page.rows} paged={d.page} id={(o) => o.id} onOpen={open} openLabel={(o) => o.reference} empty={["No orders are waiting for verification"]} columns={[
      { key: "customer", label: "Customer", cell: (o) => <Person lead={<Avatar name={o.customer.name} />} name={o.customer.name} detail={o.reference} /> },
      { key: "balance", label: "COD balance", num: true, cell: (o) => money(o.balance) },
      { key: "flags", label: "Flags", cell: (o) => <span className="inline-flex flex-wrap gap-1">{o.flags.map((f: string) => <Badge key={f} tone="warn">{f}</Badge>)}{!o.flags.length && <Badge tone="good">No flags</Badge>}</span> },
      { key: "note", label: "Review note", cell: (o) => o.risk_note }]}
      actions={(o) => <><ActionButton name="risk" label="Review" hidden={{ order_id: o.id }} /><ActionButton name="verify" look="primary" hidden={{ order_id: o.id }} /></>} />}</Page>;
}

/** Read one barcode with the camera, then stop. */
function Camera1({ onCode, onClose }: { onCode: (code: string) => void; onClose: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [hint, setHint] = useState("Hold one barcode inside the frame.");
  useEffect(() => {
    let done = false, stop = () => {};
    const start = async () => {
      try {
        if (!navigator.mediaDevices?.getUserMedia) throw new Error("unavailable");
        const { BrowserMultiFormatOneDReader } = await import("@zxing/browser");
        const controls = await new BrowserMultiFormatOneDReader().decodeFromConstraints({ audio: false, video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 } } }, video.current!,
          (result) => { if (result && !done) { done = true; onCode(result.getText().trim()); } });
        stop = () => controls.stop();
        if (done) stop();
      } catch (e) {
        if (!done) setHint(e instanceof Error && e.name === "NotAllowedError" ? "Camera access is blocked. Allow it in the browser settings or type the code under the barcode." : "The camera is not available. Type the code under the barcode or use a USB scanner.");
      }
    };
    void start();
    const hide = () => { if (document.hidden) onClose(); };
    document.addEventListener("visibilitychange", hide);
    return () => { done = true; stop(); document.removeEventListener("visibilitychange", hide); };
  }, []);
  return <Modal title="Scan barcode" onClose={onClose}><video ref={video} muted playsInline className="aspect-video w-full rounded-md bg-black object-cover" /><p role="status" className="mt-3 text-center text-ink-soft">{hint}</p></Modal>;
}
function PackCard({ o }: { o: Row }) {
  const open = useOpenOrder();
  const [code, setCode] = useState("");
  const [camera, setCamera] = useState(false);
  const field = useRef<HTMLInputElement>(null);
  const { run, busy, error } = useAction("scan", () => { setCode(""); field.current?.focus(); });
  const check = (value: string) => void run({ order_id: o.id, code: value });
  return <section aria-label={o.reference} className="panel p-5"><div className="mb-4 flex items-center justify-between gap-3"><Person lead={<Avatar name={o.customer.name} />} name={o.reference} detail={o.customer.name} />{o.done ? <Badge tone="good">Pack complete</Badge> : <Badge tone="warn">Scan units</Badge>}</div>
    <ul className="space-y-2">{o.lines.map((x: Row, i: number) => <li key={x.product.slug} className="flex items-center gap-3 rounded-md bg-raised px-3 py-2 shadow-soft"><Photo src={x.product.image} className="size-10" /><span className="min-w-0 flex-1 leading-tight"><span className="block truncate font-medium">{x.title}</span><span className="text-xs text-ink-soft">{x.product.slug}</span></span><span className={cx("tabular font-semibold", o.units[i] === x.quantity && "text-success-ink")}>{o.units[i]} / {x.quantity}</span></li>)}</ul>
    {!o.done && <form className="mt-4 flex items-end gap-2" onSubmit={(e: FormEvent) => { e.preventDefault(); check(code); }}><div className="flex-1"><Labelled label="Barcode">{(id) => <input ref={field} id={id} required maxLength={80} value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" className={cx(input, "h-9")} />}</Labelled></div><Button type="submit" look="primary" size="md" busy={busy}>Check unit</Button></form>}
    {error && <p role="alert" className="mt-2 text-sm text-danger-ink">{error}</p>}
    <div className="mt-4 flex flex-wrap gap-2">{!o.done && <Button onClick={() => setCamera(true)}><Camera />Scan with camera</Button>}<Button look={o.done ? "primary" : "secondary"} onClick={() => open(o)}>Choose courier</Button></div>
    {camera && <Camera1 onClose={() => setCamera(false)} onCode={(c) => { setCamera(false); setCode(c); check(c); }} />}</section>;
}
export function Packing() {
  return <Page name="packing" title="Packing station" sub={(d) => (d.policy.require_scan ? "Every unit must be scanned before booking." : "Scanning is optional. Once started, it must be finished before booking.")}
    tools={(d) => <ActionButton size="md" name="scan_policy" label={d.policy.require_scan ? "Make scanning optional" : "Require scanning"} hidden={{ required: d.policy.require_scan ? "no" : "yes" }} />}>{(d) => <>
    <div className="mb-3"><SearchBox placeholder="Order, product, customer" /></div>{d.page.rows.length ? <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-2">{d.page.rows.map((o: Row) => <PackCard key={o.id} o={o} />)}</div> : <div className="panel"><Empty title="No orders to pack" text="Verified orders appear here." /></div>}<Pager page={d.page} /></>}</Page>;
}

export function Ndr() {
  const open = useOpenOrder(), { change } = useQuery(), from = usePage("ndr");
  return <div className="board"><Head title="Delivery issues" sub="Failed attempts and parcels that return to you" /><Loaded from={from}>{(d) => <>
    <Tabs label="Queue" value={d.view} onChange={(k) => change({ view: k })} options={d.tabs.map(([k, name, n]: [string, string, number]) => [k, <>{name} <Badge>{count(n)}</Badge></>])} />
    <Table name="ndr" label="Parcels" rows={d.page.rows} paged={d.page} id={(o) => o.id} onOpen={open} openLabel={(o) => o.reference} empty={["No parcels in this queue"]} columns={[
      { key: "order", label: "Order", cell: (o) => <Person lead={<Avatar name={o.customer.name} />} name={o.reference} detail={o.customer.name} /> }, { key: "phone", label: "Phone", cell: (o) => o.customer.phone },
      { key: "place", label: "Destination", cell: (o) => `${o.customer.city} ${o.customer.pin}` }, { key: "awb", label: "AWB", cell: (o) => o.shipment?.awb }, { key: "status", label: "Status", cell: (o) => <State of={o.fulfilment} /> },
      { key: "attempts", label: "Attempts", cell: (o) => <span className="block text-sm whitespace-normal">{o.attempts.map((a: Row, i: number) => <span key={i} className="block">{i + 1}. {a.reason} · {a.resolution || "Open"}{(a.note || a.instruction) && <span className="text-ink-soft"> · {a.note} {a.instruction}</span>}</span>)}</span> }]}
      actions={d.view === "open" ? (o) => <><ActionButton name="retry" label="Reattempt" look="primary" hidden={{ order_id: o.id }} /><ActionButton name="rto" hidden={{ order_id: o.id }} /></> : d.view === "transit" ? (o) => <ActionButton name="ndr" hidden={{ order_id: o.id }} /> : undefined} />
    <div className="mt-4 grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-2"><div><h2 className="mb-3 text-xl font-medium">RTO by courier</h2><Table name="rto" label="RTO by courier" rows={d.couriers} columns={courierColumns} id={(c) => c.name} empty={["No dispatched orders yet"]} /></div>
      <Section title="RTO reasons">{d.reasons.length ? <ul className="divide-y">{d.reasons.map(([r, n]: [string, number]) => <li key={r} className="flex justify-between gap-3 py-2.5"><span>{r}</span><span className="tabular font-medium">{n}</span></li>)}</ul> : <Empty title="No returns to origin" />}</Section></div></>}</Loaded></div>;
}

export function Returns() {
  const open = useOpenOrder(), { change } = useQuery(), { can } = useSession();
  return <Page name="returns" title="Returns" sub="Returns, exchanges, refunds and cancelled payments">{(d) => <><Tabs label="View" value={d.view} options={d.tabs} onChange={(k) => change({ view: k })} />
    <Table name="returns" label="Returns" rows={d.page.rows} paged={d.page} id={(o) => o.id} onOpen={(o) => { if (o.case || can.dispatch) open(o); }} openLabel={(o) => o.reference} empty={["No returns in this view"]} filters={<SearchBox placeholder="Order, AWB, customer" />} columns={[
      { key: "order", label: "Order", cell: (o) => <Person lead={<Avatar name={o.customer.name} />} name={o.reference} detail={o.customer.name} /> }, { key: "items", label: "Items", cell: (o) => o.lines.map((x: Row) => `${x.quantity} × ${x.title}`).join(", ") },
      { key: "kind", label: "Type", cell: (o) => o.case?.kind ?? "—" }, { key: "status", label: "Status", cell: (o) => (o.case ? <State of={o.returns} /> : <State of={o.fulfilment} />) },
      { key: "reason", label: "Reason", cell: (o) => o.case && <span title={o.case.inspection}>{o.case.reason}</span> }, { key: "amount", label: "Amount", num: true, cell: (o) => (o.case?.amount ? money(o.case.amount) : "—") }, { key: "replacement", label: "Replacement", cell: (o) => o.replacement ?? "—" }]}
      actions={(o) => (o.returns[0] === "none" ? <ActionButton name="open_case" hidden={{ order_id: o.id }} /> : o.returns[0] === "inbound" ? <ActionButton name="receive" look="primary" hidden={{ order_id: o.id }} /> : o.returns[0] === "refund_due" ? (can.owner ? <ActionButton name="refund" look="primary" hidden={{ order_id: o.id }} /> : <span className="text-sm text-ink-soft">Waiting for the owner</span>) : null)} /></>}</Page>;
}

export const Couriers = () => <Page name="couriers" title="Couriers" sub="Choose how the app recommends a courier" tools={(d) => d.connected && <ActionButton size="md" name="nimbus_check" label="Check NimbusPost connection" />}>{(d) => <div className="board grid grid-cols-[minmax(0,1fr)] items-start gap-4 lg:grid-cols-2"><Section title="Automatic recommendation"><ActionForm key={d.policy.revision} name="courier_policy" hidden={{ revision: d.policy.revision }} defaults={d.initial} /></Section>
  <div><h2 className="mb-3 text-xl font-medium">Performance, all time</h2><Table name="couriers" label="Courier performance" rows={d.couriers} columns={courierColumns} id={(c) => c.name} empty={["No dispatched orders yet"]} />{!d.connected && <p className="mt-3 text-sm text-ink-soft">NimbusPost is not connected. The recommendation starts when it is. Until then, staff enter each booking in the order.</p>}{d.connected && <p className="mt-3 text-sm text-ink-soft">{d.live ? "Real NimbusPost bookings are on. Each booking charges your wallet." : "NimbusPost is connected for prices and tracking. Real bookings are switched off."}</p>}</div></div>}</Page>;

const digits = (v: string) => Math.max(0, Math.min(99, Math.floor(Number(v) || 0)));
/** An order that arrived by phone, chat or in person. */
export function NewOrder() {
  const [bag, setBag] = useState<Record<string, number>>({});
  const [purpose, setPurpose] = useState("sale");
  const [handover, setHandover] = useState(false);
  const sale = purpose === "sale";
  return <Page name="new-order" title="New order" sub="For orders by phone, chat or in person. Website orders arrive by themselves.">{(d) => {
    if (!d.products.length) return <Note>Add a product first.</Note>;
    const chosen = d.products.filter((p: Row) => bag[p.slug]);
    const total = chosen.reduce((n: number, p: Row) => n + p.price * bag[p.slug], 0);
    const hidden = {
      purpose, handover, items: chosen.map((p: Row) => `${p.slug}:${bag[p.slug]}`).join(","),
      ...(handover && { street: "", city: "", state: "", pin: "", notes: "" }), ...(!sale && { discount: 0, paid: 0, method: d.methods[0], reference: "" }),
    };
    return <div className="board grid grid-cols-[minmax(0,1fr)] items-start gap-4 xl:grid-cols-2"><Section title="Products" sub={chosen.length ? `Items total ${money(total)}` : "Set the quantity of each product."}><ul className="divide-y">{d.products.map((p: Row) => <li key={p.slug} className="flex items-center gap-3 py-2.5"><Photo src={p.image} className="size-11" /><span className="min-w-0 flex-1 leading-tight"><span className="block truncate font-medium">{p.title}</span><span className="text-xs text-ink-soft">{money(p.price)} · {p.stock.available} in stock</span></span>
      <span className="w-20 shrink-0"><input type="number" min={0} max={p.stock.available} disabled={!p.stock.available} aria-label={`Quantity of ${p.title}`} value={bag[p.slug] || ""} placeholder="0" onChange={(e) => setBag({ ...bag, [p.slug]: Math.min(p.stock.available, digits(e.target.value)) })} className={cx(input, "h-9")} /></span></li>)}</ul></Section>
      <Section title="Order"><div className="mb-4 space-y-3"><Segmented label="Type" value={purpose} options={d.purposes} onChange={setPurpose} />{!sale && <p className="text-sm text-ink-soft">This order is free. Its product cost still counts in your profit.</p>}<Switch label="Already handed over in person" checked={handover} onChange={setHandover} /></div>
        <ActionForm name="new_order" hidden={hidden} defaults={{ day: d.today, discount: 0, paid: 0 }} required={handover ? [] : ["street", "city", "state", "pin"]} onDone={() => setBag({})} /></Section></div>;
  }}</Page>;
}

const linkTones = { Open: "info", Ordered: "good", Expired: "muted", Withdrawn: "muted" } as const;
const copy = (link: string) => navigator.clipboard.writeText(link).then(() => toast("Link copied"), () => toast("The browser did not allow copying.", false));
/** Links for invited customers. Each one is for one bag, paid in full on delivery. */
export function PrivateOrders() {
  const open = useOpenOrder();
  return <Page name="private-orders" title="Private orders" sub="A link for one customer, one bag and full cash on delivery. It works for 48 hours." tools={() => <ActionButton name="invite" look="primary" size="md" icon={<Plus />} />}>{(d) => <>
    <Note>The stock is not held until the customer orders. Send the link only to the mobile number you entered.</Note>
    <Table name="private-orders" label="Private links" rows={d.page.rows} paged={d.page} id={(i) => i.id} empty={["No private links yet", "Create one for a customer you know."]} columns={[
      { key: "phone", label: "Customer", cell: (i) => <span className="font-medium">{i.phone}</span> }, { key: "product", label: "Product", cell: (i) => i.product }, { key: "price", label: "Pay on delivery", num: true, cell: (i) => money(i.price) },
      { key: "state", label: "Status", cell: (i) => <Badge tone={linkTones[i.state as keyof typeof linkTones]}>{i.state}</Badge> }, { key: "expires", label: "Valid until", cell: (i) => time(i.expires_at) }]}
      actions={(i) => i.order ? <Button onClick={() => open(i.order)}>Order {i.order.reference}</Button> : i.link && <><Button onClick={() => copy(i.link)}><Copy />Copy link</Button><a className={buttonClass()} target="_blank" rel="noreferrer" href={`https://wa.me/91${i.phone}?text=${encodeURIComponent(`Your private GoGully order link: ${i.link}`)}`}><MessageCircle />WhatsApp</a><ActionButton name="revoke_invite" hidden={{ invitation_id: i.id }} /></>} /></>}</Page>;
}
