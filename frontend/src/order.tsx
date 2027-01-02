import { unpaid } from "./pages/common";
import { FileText, Printer } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { ApiError, get, type Row, useGet } from "./api";
import { ActionButton, ActionForm, input, Labelled } from "./form";
import { day, money, time } from "./format";
import { useSession } from "./session";
import { Badge, Button, cx, Facts, FileLink, Loaded, Modal, Photo, State, toast } from "./ui";

const Block = ({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) => (
  <section aria-label={title} className="border-t py-5 first:border-0 first:pt-0"><div className="mb-3 flex items-center justify-between gap-2"><h3 className="text-lg font-medium">{title}</h3>{action}</div>{children}</section>
);

export function States({ order: o }: { order: Row }) {
  return <><State of={o.fulfilment} /><State of={o.payment} />{o.returns[0] !== "none" && <State of={o.returns} />}
    {o.settlement[0] !== "none" && <State of={[o.settlement[0], o.settlement[1].toLowerCase()]} prefix="COD " />}{o.purpose[0] !== "sale" && <Badge tone="accent">{o.purpose[1]}</Badge>}{o.completed && <Badge tone="good">Completed</Badge>}</>;
}

/** Parcel size, courier comparison and booking. The recommended courier comes first. */
function Booking({ order, first }: { order: Row; first: Row }) {
  const { can } = useSession();
  const [offer, setOffer] = useState(first);
  const [size, setSize] = useState<Record<string, string>>(() => Object.fromEntries(["grams", "length", "width", "height"].map((k) => [k, String(first.parcel[k])])));
  const [busy, setBusy] = useState(false);
  const [stale, setStale] = useState(false);
  const compare = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try { setOffer(await get(`orders/${order.id}/rates?${new URLSearchParams(size)}`)); setStale(false); }
    catch (x) { toast(x instanceof ApiError ? x.message : "The request failed.", false); }
    finally { setBusy(false); }
  };
  const { parcel, rates, live } = offer;
  const manual = <ActionForm name="book_manual" hidden={{ order_id: order.id }} defaults={first.parcel} />;
  if (!offer.connected) return <><p className="mb-4 text-ink-soft">NimbusPost is not connected yet. Book the parcel on the courier's site, then enter the booking here.</p>{manual}</>;
  return (
    <div className="space-y-4">
      <form onSubmit={compare} className="grid grid-cols-2 items-end gap-3 sm:grid-cols-5">
        {Object.entries({ grams: "Weight (g)", length: "Length (cm)", width: "Width (cm)", height: "Height (cm)" }).map(([k, label]) =>
          <Labelled key={k} label={label}>{(id) => <input id={id} type="number" min={1} max={k === "grams" ? 30000 : 200} required value={size[k]} onChange={(e) => { setSize({ ...size, [k]: e.target.value }); setStale(true); }} className={cx(input, "h-9")} />}</Labelled>)}
        <Button type="submit" size="md" busy={busy}>Compare</Button></form>
      <p className="text-sm text-ink-soft">Chargeable {parcel.chargeable} g · Volumetric {parcel.volumetric} g · {rates.reason}</p>
      <p className="text-sm text-ink-soft">{live ? "NimbusPost prices, before GST. A booking charges your NimbusPost wallet." : "NimbusPost prices, before GST. Real bookings are switched off, so enter the booking by hand."}</p>
      {!rates.choices.length && <p className="font-medium">No courier price is available.</p>}
      <ul className="divide-y rounded-md border bg-raised">{rates.choices.map((r: Row, i: number) => <li key={r.name} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5">
        <span className="flex-1 font-medium">{r.name} {i === 0 && <Badge tone="good">Recommended</Badge>}</span><span className="tabular text-sm text-ink-soft">{r.days === null ? "Time unknown" : `${r.days} days`}</span><span className="tabular font-medium">{money(r.fee)}</span>
        {!live ? null : stale ? <span className="text-sm text-ink-soft">Compare again to book</span> : (can.owner || offer.override || i === 0) && <ActionButton name="book" label="Book" look={i === 0 ? "primary" : "secondary"} hidden={{ order_id: order.id, revision: offer.revision, courier: r.name, grams: parcel.grams, length: parcel.length, width: parcel.width, height: parcel.height }} />}</li>)}</ul>
      <details className="border-t pt-3"><summary className="font-medium">Booked somewhere else?</summary><div className="mt-3">{manual}</div></details>
    </div>
  );
}

/** The step that moves this order forward. */
function NextStep({ d }: { d: Row }) {
  const { can } = useSession();
  const o = d.order, id = { order_id: o.id };
  const state = o.fulfilment[0], back = o.returns[0], cod = o.settlement[0];
  const issue = o.attempts?.find((a: Row) => !a.resolution);
  const inPerson = !o.cod && <ActionButton name="hand_over" size="md" hidden={id} />;
  if (d.problem === "Cancelled at NimbusPost" && state === "booked") return <><p className="mb-3"><b>{d.problem}.</b> Cancel this booking here too, then book again.</p><ActionButton name="cancel_booking" size="md" hidden={id} /></>;
  if (d.problem && d.problem !== "Cancelled at NimbusPost") return <><p className="mb-3"><b>{d.problem}.</b> Claim the value from the courier and call the customer. Then close the order. {o.due > 0 ? `The ${money(o.due)} paid online becomes a refund.` : "No refund is due."}</p><ActionButton name="close_lost" look="primary" size="md" hidden={id} /></>;
  if (state === "unpaid") return <><p className="mb-3 text-ink-soft">Waiting for the online payment. The stock is held for 30 minutes. Did the customer pay? Ask Razorpay.</p><ActionButton name="check_payment" look="primary" size="md" hidden={id} /></>;
  if (state === "expired" && unpaid(o)) return <><p className="mb-3 text-ink-soft">No payment arrived, so the stock was released. If the customer says they paid, ask Razorpay.</p><ActionButton name="check_payment" size="md" hidden={id} /></>;
  if (state === "verify") return <><p className="mb-3">{o.payment[0] === "free" ? "No payment is needed." : o.due > 0 ? <><b className="text-success-ink">Payment verified.</b> {money(o.due)} received.</> : "Cash on delivery."}{o.balance > 0 && ` The courier collects ${money(o.balance)}.`} Check the address below, then move the order to shipping.</p><div className="flex flex-wrap gap-2"><ActionButton name="verify" look="primary" size="md" hidden={id} />{inPerson}</div></>;
  if (state === "packing" && d.rates) return <><Booking order={o} first={d} />{inPerson && <div className="mt-4 border-t pt-4">{inPerson}</div>}</>;
  if (state === "booked") return <div className="flex flex-wrap gap-2"><ActionButton name="dispatch" look="primary" size="md" hidden={id} /><ActionButton name="pickup" size="md" hidden={id} defaults={{ day: d.tomorrow }} /><ActionButton name="cancel_booking" size="md" hidden={id} /></div>;
  if (issue) return <><p className="mb-3"><b>{issue.reason}</b> {issue.note}</p><div className="flex flex-wrap gap-2"><ActionButton name="retry" look="primary" size="md" hidden={id} /><ActionButton name="rto" size="md" hidden={id} /></div></>;
  if (state === "shipped" || state === "out") return <div className="flex flex-wrap gap-2">{state === "shipped" && <ActionButton name="out" look="primary" size="md" hidden={id} />}<ActionButton name="deliver" look={state === "out" ? "primary" : "secondary"} size="md" hidden={id} /><ActionButton name="ndr" size="md" hidden={id} /></div>;
  if (back === "inbound") return <><p className="mb-3">{o.case.kind} · {o.case.reason}</p>{can.returns ? <ActionForm name="receive" hidden={id} /> : <p className="text-ink-soft">Waiting for the returns team.</p>}</>;
  if (back === "refund_due") return can.owner ? <><p className="mb-3">Refund {money(o.case.amount)} to the customer.</p><ActionButton name="refund" look="primary" size="md" hidden={id} /></> : <p>Waiting for the owner to refund {money(o.case.amount)}.</p>;
  const owed = cod === "pending" || cod === "mismatch";
  return <div className="flex flex-wrap items-center gap-2">
    {owed && (can.owner ? <ActionButton name="settle" look="primary" size="md" hidden={id} /> : <p>Waiting for the courier to transfer {money(o.balance)}.</p>)}
    {state === "delivered" && back === "none" && <ActionButton name="open_case" label="Return or exchange" size="md" hidden={id} />}
    {!owed && !(state === "delivered" && back === "none" && can.returns) && <p className="text-ink-soft">No open step.</p>}</div>;
}

export function OrderPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const from = useGet(`orders/${encodeURIComponent(id)}`);
  const { can } = useSession();
  const o = from.data?.order;
  return (
    <Modal sheet title={o?.reference ?? "Order"} sub={o && <>{time(o.created_at)}{from.data!.replaces && ` · Replacement for ${from.data!.replaces}`}</>} onClose={onClose}>
      <Loaded from={from}>{(d) => { const a = d.address, s = o!.shipment; return <>
        <div className="mb-5 flex flex-wrap gap-1.5"><States order={o!} /></div>
        <Block title={`Next: ${o!.next_step}`}><NextStep d={d} /></Block>
        <Block title="Items"><ul className="space-y-2">{o!.lines.map((x: Row) => <li key={x.product.slug} className="flex items-center gap-3"><Photo src={x.product.image} className="size-11" /><span className="min-w-0 flex-1 leading-tight"><span className="block truncate font-medium">{x.title}</span><span className="text-xs text-ink-soft">{x.quantity} × {money(x.price)}</span></span><span className="tabular">{money(x.amount)}</span></li>)}</ul>
          <dl className="tabular mt-4 grid grid-cols-2 gap-y-1 border-t pt-3 [&>dd]:text-right [&>dt]:text-ink-soft"><dt>Discount{d.coupon && ` · ${d.coupon}`}</dt><dd>{money(d.discount)}</dd><dt>Total</dt><dd className="font-semibold">{money(o!.total)}</dd><dt>{unpaid(o!) ? "Not paid yet" : "Paid in advance"}</dt><dd>{money(o!.due)}</dd><dt>COD balance</dt><dd>{money(o!.balance)}</dd></dl></Block>
        <Block title="Customer"><Facts rows={[["Name", a.name], ["Phone", a.phone], ["Address", [a.street, a.city, `${a.state} ${a.pin}`.trim()].filter(Boolean).join(", ")], ["Notes", a.notes]]} /></Block>
        <Block title="Shipment" action={can.dispatch && <span className="flex gap-2">{["booked", "shipped", "out"].includes(o!.fulfilment[0]) && <FileLink href={`/document/labels/${o!.id}/`}><Printer />Label</FileLink>}<FileLink href={`/document/slip/${o!.id}/`}><Printer />Packing slip</FileLink>{d.invoice_ready && <FileLink href={`/document/invoice/${o!.id}/`}><FileText />Invoice</FileLink>}</span>}>
          {s ? <Facts rows={[["Courier", `${s.courier}${s.manual ? " · manual choice" : ""}`], ["AWB", s.link ? <a className="underline" href={s.link} target="_blank" rel="noreferrer">{s.awb}</a> : s.awb], ["Pickup", s.pickup_at && day(s.pickup_at)], ["Dispatched", s.dispatched_at && time(s.dispatched_at)], ...(can.owner ? [["Fee", money(s.fee)] as [string, ReactNode]] : [])]} /> : <p className="text-ink-soft">{o!.fulfilment[0] === "delivered" ? "Handed over in person." : "Not booked yet."}</p>}
          {d.tracking.length > 0 && <ol className="mt-4 space-y-2 border-l pl-4 text-sm">{d.tracking.map((t: Row, i: number) => <li key={i}>{t.status}{t.note && ` · ${t.note}`}<span className="block text-xs text-ink-faint">{time(t.created_at)}</span></li>)}</ol>}</Block>
        {can.owner && <Block title="Other costs" action={<ActionButton name="order_cost" label="Edit" hidden={{ order_id: o!.id }} defaults={{ amount: Math.floor(d.other_cost / 100) }} />}><p className="tabular">{money(d.other_cost)}</p></Block>}
        <Block title="History"><ol className="space-y-2.5 text-sm">{d.events.map((e: Row, i: number) => <li key={i}><span className="font-medium">{e.actor_name}</span> {e.axis}: {e.before && `${e.before} to `}{e.after}{e.note && ` · ${e.note}`}<span className="block text-xs text-ink-faint">{time(e.created_at)}</span></li>)}</ol></Block>
        <div className="flex flex-wrap justify-end gap-2 border-t pt-4">{["unpaid", "verify", "packing"].includes(o!.fulfilment[0]) && <ActionButton name="cancel" hidden={{ order_id: o!.id }} />}
          {o!.payment[0] !== "free" && ["verify", "packing"].includes(o!.fulfilment[0]) && <ActionButton name="reverse" hidden={{ order_id: o!.id }} />}</div>
      </>; }}</Loaded>
    </Modal>
  );
}
