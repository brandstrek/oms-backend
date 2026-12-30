import { Download, FileText, UserPlus } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { Link } from "react-router";
import { ApiError, post, refresh, type Row } from "../api";
import { FactorForm, PasswordForm } from "../auth";
import { ActionButton, input, Labelled } from "../form";
import { count, day, money, plural, time } from "../format";
import { useSession } from "../session";
import { Period, Table } from "../table";
import { Avatar, Badge, Button, cx, Empty, FileLink, Head, Modal, Person, Section, Stats, toast } from "../ui";
import { Page } from "./common";

export const Alerts = () => <Page name="alerts" title="Notifications" sub={(d) => `${count(d.rows.filter((n: Row) => !n.read).length)} unread`} tools={(d) => d.rows.some((n: Row) => !n.read) && <ActionButton name="read_alerts" size="md" />}>{(d) => <div className="panel overflow-hidden">{d.rows.length ? <ul className="divide-y">{d.rows.map((n: Row) => <li key={n.id}><Link to={n.url} className="flex items-center gap-3 px-5 py-3 transition-colors hover:bg-subtle"><span className={cx("size-2 shrink-0 rounded-full", n.read ? "bg-line-strong" : "bg-accent")} role="img" aria-label={n.read ? "Read" : "Unread"} /><span className="min-w-0 flex-1 leading-tight"><span className={cx("block", !n.read && "font-medium")}>{n.title}</span><span className="block truncate text-sm text-ink-soft">{n.detail}</span></span></Link></li>)}</ul> : <Empty title="Nothing needs attention" />}</div>}</Page>;

export const Daily = () => <Page name="daily" title="Daily reports" sub="The daily close runs at 00:10 IST" tools={() => <ActionButton name="daily" size="md" look="primary" />}>{(d) => <><Stats items={[{ label: "Orders today", value: count(d.live.orders) }, { label: "Net sales today", value: money(d.live.sales) }, { label: "Profit today", value: money(d.live.profit) }, { label: "Open orders", value: count(d.live.open) }, { label: "In transit", value: count(d.live.transit) }]} />
  <Table name="daily" label="Daily reports" rows={d.rows} id={(r) => r.date} empty={["No reports yet"]} columns={[{ key: "date", label: "Date", cell: (r) => <span className="font-medium">{day(r.date)}</span> }, { key: "orders", label: "Orders", num: true, cell: (r) => r.data.orders }, { key: "sales", label: "Net sales", num: true, cell: (r) => money(r.data.sales) }, { key: "profit", label: "Profit", num: true, cell: (r) => money(r.data.profit) }, { key: "cod", label: "COD pending", num: true, cell: (r) => money(r.data.cod) }, { key: "state", label: "Status", cell: (r) => (r.closed ? <Badge tone="good">Closed</Badge> : <Badge tone="warn">Interim</Badge>) }]} /></>}</Page>;

export const Performance = () => <Page name="performance" title="Staff performance" sub="Steps recorded in this period" tools={(d) => <Period data={d} />}>{(d) => <Table name="performance" label="Staff" rows={d.people} id={(p) => p.name} empty={["No work recorded in this period"]} columns={[{ key: "name", label: "Person", cell: (p) => <Person lead={<Avatar name={p.name} />} name={p.name} /> }, { key: "total", label: "Steps", num: true, cell: (p) => count(p.total) }, { key: "average", label: "Average pack", num: true, cell: (p) => (p.average == null ? "—" : `${p.average} s`) }, { key: "work", label: "Work", cell: (p) => <span className="inline-flex flex-wrap gap-1">{p.work.map(([k, n]: [string, number]) => <Badge key={k}>{k} · {n}</Badge>)}</span> }]} />}</Page>;

export const Exports = () => <Page name="exports" title="Exports" sub="Files contain customer and financial data. Store them privately." tools={(d) => <Period data={d} />}>{(d) => <ul className="grid gap-3 md:grid-cols-2">{d.reports.map((r: string) => <li key={r} className="panel flex flex-wrap items-center gap-3 px-5 py-4"><FileText className="size-5 text-accent-ink" aria-hidden /><span className="flex-1 font-medium capitalize">{r.replaceAll("_", " ")}</span><span className="flex gap-2">{[["csv", "CSV"], ["xlsx", "Excel"], ["pdf", "PDF"]].map(([k, name]) => <FileLink key={k} aria-label={`${r} ${name}`} href={`/export/${r}.${k}?from=${d.start}&to=${d.end}`}><Download />{name}</FileLink>)}</span></li>)}</ul>}</Page>;

function NewStaff({ roles, onClose }: { roles: string[]; onClose: () => void }) {
  const [issued, setIssued] = useState<Row | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const send = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setBusy(true);
    try { setIssued(await post("staff", Object.fromEntries(new FormData(e.currentTarget)))); refresh(); }
    catch (x) { setError(x instanceof ApiError ? x.message : "The request failed."); }
    setBusy(false);
  };
  return <Modal title="Create staff account" onClose={onClose}>{issued ? <div className="space-y-4"><p className="font-medium">Copy these details now. The password is shown once.</p><dl className="rounded-md border bg-raised p-4 font-mono text-sm"><dt className="sr-only">Username</dt><dd>{issued.username}</dd><dt className="sr-only">Password</dt><dd className="break-all">{issued.password}</dd></dl><div className="flex justify-end"><Button look="primary" size="md" onClick={onClose}>I copied them</Button></div></div>
    : <form onSubmit={send} className="grid gap-4 sm:grid-cols-2"><Labelled label="Name">{(id) => <input id={id} name="name" required minLength={2} maxLength={48} className={cx(input, "h-9")} />}</Labelled><Labelled label="Username">{(id) => <input id={id} name="username" required minLength={3} maxLength={40} pattern="[A-Za-z0-9_\-]+" autoCapitalize="none" autoComplete="off" className={cx(input, "h-9")} />}</Labelled><Labelled label="Role">{(id) => <select id={id} name="role" className={cx(input, "h-9")}>{roles.map((r) => <option key={r}>{r}</option>)}</select>}</Labelled>
      {error && <p role="alert" className="text-sm text-danger-ink sm:col-span-2">{error}</p>}<div className="flex justify-end sm:col-span-2"><Button type="submit" look="primary" size="md" busy={busy}>Create account</Button></div></form>}</Modal>;
}
export function Team() {
  const [open, setOpen] = useState(false);
  return <Page name="team" title="Staff access" sub={(d) => plural(d.rows.filter((m: Row) => m.active).length, "active person", "active people")} tools={() => <Button look="primary" size="md" onClick={() => setOpen(true)}><UserPlus />Add staff</Button>}>{(d) => <>{open && <NewStaff roles={d.roles} onClose={() => setOpen(false)} />}
    <Table name="team" label="Staff" rows={d.rows} id={(m) => m.id} empty={["No staff yet"]} columns={[{ key: "name", label: "Person", cell: (m) => <Person lead={<Avatar name={m.name || m.username} />} name={m.name || m.username} detail={m.username} /> }, { key: "role", label: "Role", cell: (m) => m.role }, { key: "state", label: "Status", cell: (m) => (m.active ? <Badge tone="good">Active</Badge> : <Badge>Revoked</Badge>) }]} actions={(m) => (m.active && m.role !== "Owner" ? <ActionButton name="revoke" hidden={{ membership_id: m.id }} /> : null)} /></>}</Page>;
}
export const ActivityLog = () => <Page name="activity" title="Activity" sub="Every change, with its person and result">{(d) => <Table name="activity" label="Activity" rows={d.page.rows} paged={d.page} id={(a) => a.id} empty={["No activity yet"]} columns={[{ key: "actor", label: "Person", cell: (a) => <Person lead={<Avatar name={a.actor} />} name={a.actor} /> }, { key: "operation", label: "Operation", cell: (a) => a.operation }, { key: "target", label: "Result", cell: (a) => <span title={a.target}>{a.target}</span> }, { key: "time", label: "Time", cell: (a) => time(a.created_at) }]} />}</Page>;

export function Security() {
  const [round, setRound] = useState(0);
  return <div className="board"><Head title="Security" sub="Your own sign-in settings" /><div className="grid grid-cols-[minmax(0,1fr)] items-start gap-4 lg:grid-cols-2"><Section title="Password" sub="A change signs out your other sessions."><PasswordForm key={round} onDone={() => setRound(round + 1)} /></Section><Section title="Two-factor authentication" sub="Ask for an authenticator code at each sign-in."><FactorForm /></Section></div></div>;
}

type InstallEvent = Event & { prompt: () => Promise<void> };
let installer: InstallEvent | null = null;
window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installer = e as InstallEvent; });
const bytes = (s: string) => Uint8Array.from(atob(s.replaceAll("-", "+").replaceAll("_", "/")), (c) => c.charCodeAt(0));

async function enable() {
  if (!("PushManager" in window)) throw new ApiError("This browser has no push support. On iPhone, install the app first.");
  if ((await Notification.requestPermission()) !== "granted") throw new ApiError("Notifications are blocked in the browser settings.");
  const { publicKey } = await post("device/status");
  const worker = await navigator.serviceWorker.ready;
  await (await worker.pushManager.getSubscription())?.unsubscribe();
  const subscription = await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(publicKey) });
  await post("device/enable", { subscription: subscription.toJSON() });
  return "Notifications are on for this business and device.";
}
export function Mobile() {
  const { brand } = useSession();
  const [busy, setBusy] = useState(false);
  const [, show] = useState(0);
  useEffect(() => { const seen = () => show((n) => n + 1); window.addEventListener("beforeinstallprompt", seen); return () => window.removeEventListener("beforeinstallprompt", seen); }, []);
  const run = async (work: () => Promise<string>) => { setBusy(true); try { toast(await work()); } catch (e) { toast(e instanceof Error ? e.message : "The request failed.", false); } setBusy(false); };
  return <div className="board"><Head title="Mobile app" sub="Use the OMS like an app on this device" /><div className="grid grid-cols-[minmax(0,1fr)] items-start gap-4 lg:grid-cols-2">
    <Section title="Install the app"><p className="mb-4 text-ink-soft">On iPhone, use Share, then Add to Home Screen.</p><Button look="primary" size="md" onClick={() => { if (installer) void installer.prompt(); else toast("Use your browser menu: Install app or Add to Home Screen.", false); }}><Download />Install</Button></Section>
    <Section title={`Notifications for ${brand.name}`}><p className="mb-4 text-ink-soft">Messages contain no customer or order details. Signing out or switching business turns them off.</p><div className="flex flex-wrap gap-2"><Button look="primary" size="md" disabled={busy} onClick={() => void run(enable)}>Enable</Button><Button size="md" disabled={busy} onClick={() => void run(async () => { await post("device/test"); return "The push service accepted the test."; })}>Send test</Button><Button size="md" disabled={busy} onClick={() => void run(async () => { await post("device/disable"); return "Notifications are off."; })}>Turn off</Button></div></Section></div></div>;
}
