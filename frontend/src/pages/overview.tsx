import { Boxes, ClipboardCheck, PackageCheck, Receipt, Search, ShoppingBag, Tag, Truck } from "lucide-react";
import { Link } from "react-router";
import type { Row } from "../api";
import { BarChart, DayChart, Donut, Gauge, Pipeline, Waterfall } from "../chart";
import { count, greeting, longDay, money, month, plural } from "../format";
import { useSession } from "../session";
import { Period, Table } from "../table";
import { Badge, Bars, ButtonLink, cx, Empty, Head, Loaded, Note, Section, type Stat, Stats } from "../ui";
import { orderColumns, useOpenOrder, usePage } from "./common";

export function QuickStart() {
  const { forms, can } = useSession();
  return <section aria-label="Quick start" className="flex flex-col items-center text-center"><span className="orb mt-3 size-24" aria-hidden /><h2 className="my-6 text-xl font-medium">What do you need to do today?</h2>
    <div className="mt-auto mb-3 flex flex-wrap justify-center gap-2">{forms.new_order && <ButtonLink to="/new-order"><ShoppingBag />Enter an order</ButtonLink>}{forms.po && <ButtonLink to="/purchases?new=1"><ClipboardCheck />Order stock</ButtonLink>}{forms.expense && <ButtonLink to="/expenses"><Receipt />Add an expense</ButtonLink>}{!can.owner && can.dispatch && <ButtonLink to="/packing"><Boxes />Pack orders</ButtonLink>}</div>
    <button type="button" onClick={() => window.dispatchEvent(new Event("oms:palette"))} className="flex h-12 w-full items-center gap-2.5 rounded-md border bg-raised px-3.5 text-ink-soft shadow-soft hover:bg-subtle"><Search className="size-4" /><span className="flex-1 truncate text-left">Search orders, pages, actions</span><kbd aria-hidden className="rounded-xs border px-1.5 font-sans text-2xs">Ctrl K</kbd></button></section>;
}
const Queues = ({ rows }: { rows: [string, number, string, string][] }) => (rows.some((r) => r[1]) ?
  <ul className="divide-y">{rows.filter((r) => r[1]).map(([name, n, url]) => <li key={name}><Link to={url} className="flex items-center justify-between gap-3 py-2.5 hover:underline"><span>{name}</span><Badge tone="accent">{count(n)}</Badge></Link></li>)}</ul> : <Empty title="No work waiting" text="New orders and returns will appear here." />);

const short = (paise: number) => `₹${new Intl.NumberFormat("en-IN", { notation: "compact", maximumFractionDigits: 1 }).format(paise / 100)}`;
const cards = { blue: "bg-accent-soft text-accent-ink", plain: "bg-raised text-ink", green: "bg-success-soft text-success-ink", red: "bg-danger-soft text-danger-ink" };
/** The four figures that the owner reads first. */
const Big = ({ items }: { items: { label: string; value: string; hint: string; to: string; look: keyof typeof cards }[] }) => (
  <dl className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">{items.map((s) => <div key={s.label} className={cx("relative rounded-lg border px-4 py-4 sm:px-5 shadow-soft transition-transform hover:-translate-y-0.5", cards[s.look])}>
    <dt className="font-medium"><Link className="after:absolute after:inset-0" to={s.to}>{s.label}</Link></dt><dd className="tabular mt-1 text-2xl font-semibold sm:text-3xl tracking-tight">{s.value}</dd><dd className="mt-1 text-sm">{s.hint}</dd></div>)}</dl>
);

function Figures({ d }: { d: Row }) {
  const x = d.data, m = x.money, p = x.pnl;
  const stats: Stat[] = [
    { label: "Net profit", value: money(p.net), to: "/profit", hint: `After ${money(p.overhead)} expenses`, tone: p.net < 0 ? "bad" : undefined },
    { label: "Order value", value: money(x.value), to: "/orders", hint: x.change == null ? "All sale orders" : `${x.change > 0 ? "+" : ""}${x.change}% against the period before` },
    { label: "Orders", value: count(x.count), to: "/orders?purpose=sale", hint: `${money(x.average)} average` }, { label: "Units sold", value: count(x.units), to: "/costs", hint: x.free.count ? `${plural(x.free.count, "free order")}, cost ${money(x.free.cost)}` : "In sale orders" },
    { label: "Received", value: money(m.collected), to: "/payments", hint: "All time, less refunds" }, { label: "Pending COD", value: money(m.cod_pending), to: "/finance?view=pending", hint: "Couriers owe you", tone: m.cod_pending ? "warn" : undefined },
    { label: "Inventory value", value: money(x.stock_value), to: "/warehouse", hint: x.stock_missing ? `${plural(x.stock_missing, "product")} without cost` : `${plural(x.stock_units, "unit")} at cost` }, { label: "Refunds due", value: money(m.refund_due), to: "/returns", hint: "You owe customers", tone: m.refund_due ? "warn" : undefined },
  ];
  return <><Big items={[
    { label: "Closing balance", value: money(m.closing), to: "/capital", look: m.closing < 0 ? "red" : "blue", hint: m.capital ? "Money the business holds now" : "Add the owner money to complete it" },
    { label: "Confirmed sales revenue", value: money(x.sales), to: "/profit", look: "plain", hint: "Delivered and kept by the customer" },
    { label: "Confirmed sales profit", value: money(x.sales_profit), to: "/costs", look: x.sales_profit < 0 ? "red" : "green", hint: "After product, courier and order costs" },
    { label: "Manufacturer balance due", value: money(x.payable), to: "/purchases", look: "red", hint: x.advance ? `Now. Advance paid: ${money(x.advance)}` : "Now, for goods received" }]} />
    {p.missing > 0 && <Note tone="warn">{plural(p.missing, "sold line")} without a unit cost. Add the cost in Product margins, or the profit is too high.</Note>}
    <Stats items={stats} /></>;
}

function Charts({ d }: { d: Row }) {
  const x = d.data, days = x.series.map((r: Row) => r.day), pick = (k: string) => x.series.map((r: Row) => r[k]);
  const flow = (rows: Row[], name: (r: Row) => string) => rows.map((r) => ({ name: name(r), values: [r.spent, r.sales] }));
  const paid = [{ name: "Money out", color: 2 as const }, { name: "Confirmed sales", color: 3 as const }];
  const spent = x.spending.reduce((n: number, r: Row) => n + r.amount, 0);
  const known: string[] = x.categories, other = spent - x.spending.reduce((n: number, r: Row) => n + (known.includes(r.name) ? r.amount : 0), 0);
  const costs = [...known.map((name, i) => ({ name, value: x.spending.find((r: Row) => r.name === name)?.amount ?? 0, color: i + 1 })), { name: "All other", value: other, color: 6 }];
  const icons = [ClipboardCheck, Boxes, Tag, Truck, PackageCheck], links = ["/orders?status=verify", "/packing", "/shipping?status=booked", "/shipping", "/orders?status=delivered"];
  const best = x.products.some((r: Row) => r.value);
  return <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-6 lg:*:col-span-3">
    <div className="lg:col-span-4!"><DayChart title="Order value by day" sub="Sale orders, by order date" days={days} format={money} axis={short} series={[{ name: "Prepaid", values: pick("prepaid"), color: 1 }, { name: "Cash on delivery", values: pick("cod"), color: 2 }]} /></div>
    <div className="lg:col-span-2!"><Donut title="Payment type" sub="Share of order value" unit="order value" head="Type" format={money} middle={short} rows={[{ name: "Prepaid", value: x.prepaid, color: 1 }, { name: "Cash on delivery", value: x.cod, color: 2 }]} empty="Sale orders fill this chart." /></div>
    <Section title="Order pipeline" sub="Where the orders of this period are now" link={{ to: "/orders" }}><div className="pt-4"><Pipeline steps={x.pipeline.map((r: Row, i: number) => ({ name: r.name, count: r.count, icon: icons[i], to: links[i] }))} /></div></Section>
    <Section title="Delivery results" sub={`${plural(x.dispatched, "dispatched order")} in this period`} link={{ to: "/couriers" }}><div className="grid grid-cols-2 gap-1 sm:grid-cols-4">
      <Gauge name="Delivered" value={x.success_rate} hint="Of finished" color={3} to="/couriers" /><Gauge name="Failed attempts" value={x.ndr_rate} hint="Of dispatched" color={2} to="/ndr" /><Gauge name="Sent back" value={x.rto_rate} hint="Of dispatched" color={2} to="/ndr?view=rto" /><Gauge name="Returned" value={x.return_rate} hint="Of delivered" color={2} to="/returns" /></div></Section>
    <Waterfall title="From sales to profit" sub="Confirmed sales less every cost of the period" format={money} axis={short} link="/profit" empty="Deliver an order or add an expense to see this chart." steps={[{ name: "Confirmed sales", value: x.pnl.sales, kind: "start" }, { name: "Product cost", value: x.pnl.goods, kind: "minus" }, { name: "Order costs", value: x.pnl.fees, kind: "minus" }, { name: "Expenses", value: x.pnl.overhead, kind: "minus" }, { name: "Net profit", value: x.pnl.net, kind: "result" }]} />
    <Donut title="Expenses by category" sub="Money paid out in this period" unit="paid out" head="Category" link="/expenses" format={money} middle={short} rows={costs} empty="Add an expense to see this chart." />
    <BarChart title="Money out and sales by month" sub="Expenses and stock payments, last 12 months" format={money} axis={short} series={paid} rows={flow(x.months, (r) => month(r.month))} empty="No money moved yet." />
    <BarChart title="Money out and sales by year" sub="All years" format={money} axis={short} series={paid} rows={flow(x.years, (r) => r.year)} empty="No money moved yet." />
    <Donut title="Order status" sub={x.closed ? `${plural(x.closed, "cancelled or expired order")} left out` : "Sales, promotions and shoots"} unit="orders" rows={x.outcomes.map((r: Row, i: number) => ({ name: r.name, value: r.count, color: i + 1 }))} empty="Orders fill this chart." />
    <BarChart title="Stock in, out and left" sub="Units of each product, all time" format={count} series={[{ name: "Stock in", color: 1 }, { name: "Total out", color: 2 }, { name: "Balance", color: 3 }]} rows={x.stock_flow.map((r: Row) => ({ name: r.name, values: [r.in, r.out, r.left] }))} empty="Receive stock to see this chart." />
    <BarChart title="Manufacturing batches" sub="Value received, paid and still due. Last 8 purchase orders" format={money} axis={short} series={[{ name: "Received", color: 1 }, { name: "Paid", color: 2 }, { name: "Balance due", color: 3 }]} rows={x.batches.map((b: Row) => ({ name: b.id, detail: b.supplier, values: [b.received, b.paid, b.due] }))} empty="Create a purchase order to see this chart." />
    <BarChart title="Best products" sub="Order value in this period" link="/costs" format={money} axis={short} series={[{ name: "Order value", color: 1 }]} rows={best ? x.products.map((r: Row) => ({ name: r.name, detail: plural(r.units, "unit"), values: [r.value] })) : []} empty="Sale orders fill this chart." />
  </div>;
}

export function Overview() {
  const s = useSession(), from = usePage("overview"), open = useOpenOrder();
  return <div className="board"><Head title={`${greeting()}, ${s.name.split(" ")[0]}`} sub={longDay(new Date())}>{from.data && <Period data={from.data} />}</Head>
    <Loaded from={from}>{(d) => <div className="space-y-4"><Figures d={d} /><Charts d={d} />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-3">
        <Section title="Waiting for you" link={{ to: "/orders" }}><Queues rows={d.queues} /></Section>
        <Section title="Needs attention" link={{ to: "/alerts" }}>{d.alerts.length ? <ul className="divide-y">{d.alerts.map((a: Row) => <li key={a.id}><Link className="block py-2.5 hover:underline" to={a.url}>{a.title} · {a.detail}</Link></li>)}</ul> : <Empty title="Nothing needs attention" />}</Section>
        <Section title="Low stock" link={{ to: "/products?view=low" }}>{d.data.low.length ? <ul className="divide-y">{d.data.low.slice(0, 6).map((q: Row) => <li key={q.slug} className="flex items-center justify-between gap-3 py-2"><span className="flex min-w-0 items-center gap-2.5"><img src={q.image} alt="" className="size-8 rounded-sm border object-cover" /><Link to={`/products?edit=${q.slug}`} className="truncate font-medium hover:underline">{q.title}</Link></span><Badge tone={q.stock.available ? "warn" : "bad"}>{q.stock.available} left</Badge></li>)}</ul> : <Empty title="Stock is healthy" />}</Section></div>
      <div><h2 className="mb-3 text-xl font-medium">Recent orders</h2><Table plain name="recent" label="Recent orders" columns={orderColumns} rows={d.recent.rows} id={(o) => o.id} onOpen={open} openLabel={(o) => o.reference} empty={["No orders yet"]} /></div></div>}</Loaded></div>;
}

export function Work() {
  const s = useSession(), from = usePage("work"), open = useOpenOrder();
  return <div className="board"><Head title={`${greeting()}, ${s.name.split(" ")[0]}`} sub={longDay(new Date())} /><Loaded from={from}>{(d) => <div className="space-y-4">
    <Stats items={d.queues.map(([label, value, to]: [string, number, string]) => ({ label, value: count(value), to }))} />
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-2"><Section title="My work today">{d.mine ? <Bars label="Steps today" rows={d.mine.work.map(([name, n]: [string, number]) => ({ name, value: n, text: String(n) }))} /> : <Empty title="No steps recorded today" text="Each step you finish is counted here." />}</Section><QuickStart /></div>
    <div><h2 className="mb-3 text-xl font-medium">{s.can.dispatch ? "Next orders, oldest first" : "Returns to receive"}</h2><Table name="work" label="Next orders" columns={orderColumns} rows={d.page.rows} paged={d.page} id={(o) => o.id} onOpen={open} openLabel={(o) => o.reference} empty={["No work waiting"]} /></div></div>}</Loaded></div>;
}
