import type { ReactNode } from "react";
import { useSearchParams } from "react-router";
import { type Row, useGet } from "../api";
import { money, percent, plural, time } from "../format";
import { type Column, useQuery } from "../table";
import { Avatar, Head, Loaded, Person, Photo, State } from "../ui";

/** Load one page with the filters from the address. */
export function usePage(name: string) {
  const { query } = useQuery();
  return useGet(`pages/${name}?${query}`);
}
/** A page heading that stays in place while its data loads. */
export function Page({ name, title, sub, tools, children }: {
  name: string; title: string; sub?: ReactNode | ((d: Row) => ReactNode); tools?: (d: Row) => ReactNode;
  children: (d: Row) => ReactNode;
}) {
  const from = usePage(name);
  return <><Head title={title} sub={typeof sub === "function" ? from.data && sub(from.data) : sub}>{from.data && tools?.(from.data)}</Head>
    <div aria-busy={from.loading}><Loaded from={from}>{children}</Loaded></div></>;
}
/** The open order is part of the address, so Back closes it and a link can open it. */
export function useOpenOrder() {
  const [, set] = useSearchParams();
  return (o: Row) => set((old) => { const p = new URLSearchParams(old); p.set("order", o.id); return p; });
}
/** ?new=1 opens the entry dialog of a page. */
export function useNew() {
  const [params, set] = useSearchParams();
  const toggle = (on: boolean) => set((old) => { const p = new URLSearchParams(old); if (on) p.set("new", "1"); else p.delete("new"); return p; }, { replace: !on });
  return [params.has("new"), toggle] as const;
}

const Two = ({ top, low, strong }: { top: ReactNode; low: ReactNode; strong?: boolean }) =>
  <span className="block leading-tight"><span className={strong ? "block font-medium" : "block"}>{top}</span><span className="text-xs text-ink-soft">{low}</span></span>;
const customer: Column = { key: "customer", label: "Customer", cell: (o) => <Person lead={<Avatar name={o.customer.name} />} name={o.customer.name} detail={o.customer.city} /> };
/** `due` is the amount to pay before delivery. It is received only after the payment is confirmed. */
export const unpaid = (o: Row) => ["pending", "failed"].includes(o.payment[0]);
export const orderColumns: Column[] = [
  { key: "order", label: "Order", cell: (o) => <Two strong top={o.reference} low={time(o.created_at)} /> },
  { key: "product", label: "Product", cell: (o) => { const x = o.lines[0]; return <Person lead={<Photo src={x.product.image} />} name={x.title} detail={o.lines.length > 1 && `+${o.lines.length - 1} more`} />; } },
  customer,
  { key: "quantity", label: "Qty", num: true, cell: (o) => o.lines.reduce((n: number, x: Row) => n + x.quantity, 0) },
  { key: "total", label: "Total", num: true, cell: (o) => <Two top={money(o.total)} low={o.purpose[0] !== "sale" ? o.purpose[1] : o.cod ? "COD" : "Prepaid"} /> },
  { key: "paid", label: "Paid", num: true, cell: (o) => <Two top={money(unpaid(o) ? 0 : o.due)} low={unpaid(o) ? "Not paid" : !o.total ? "Free" : !o.cod ? "In full" : o.settlement[0] === "settled" ? "COD settled" : `COD balance ${money(o.balance)}`} /> },
  { key: "status", label: "Status", cell: (o) => <span className="inline-flex gap-1"><State of={o.fulfilment} />{o.returns[0] !== "none" && <State of={o.returns} />}</span> },
  { key: "next", label: "Next action", cell: (o) => <span className="font-medium text-accent-ink">{o.next_step}</span> },
  { key: "courier", label: "Courier and AWB", cell: (o) => (o.shipment ? <Two top={o.shipment.courier} low={o.shipment.awb} /> : <span className="text-ink-faint">Not booked</span>) },
];
export const courierColumns: Column[] = [
  { key: "name", label: "Courier", cell: (c) => c.name }, { key: "sent", label: "Sent", num: true, cell: (c) => c.sent },
  { key: "success", label: "Success", num: true, cell: (c) => percent(c.success) }, { key: "rto", label: "RTO", num: true, cell: (c) => percent(c.rate) },
];
export const orders = (n: number) => plural(n, "order");
/** Paise to the whole rupees that the forms use. */
export const whole = (paise: number | null) => (paise == null ? "" : Math.floor(paise / 100));
