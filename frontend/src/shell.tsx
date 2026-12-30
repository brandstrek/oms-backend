import {
  Bell, Building2, Check as Tick, ChevronDown, ClipboardCheck, House, LogOut, Menu as MenuIcon, Monitor, Moon, Package,
  PanelLeft, Plus, Receipt, Search, ShieldCheck, ShoppingBag, Store, Sun, Ticket, X,
} from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate, useSearchParams } from "react-router";
import { Logo, Mark } from "./logo";
import { ApiError, post } from "./api";
import { ActionForm } from "./form";
import { iso } from "./format";
import { groupIcons, pageIcons } from "./icons";
import { OrderPanel } from "./order";
import { type NavItem, useReloadSession, useSession } from "./session";
import { type Theme, useTheme } from "./theme";
import { Avatar, Button, cx, Menu, MenuItem, MenuLabel, Modal, toast } from "./ui";

const round = "bg-raised shadow-soft hover:bg-subtle relative grid size-10 shrink-0 place-items-center rounded-full border";

/** Work that starts from any page. Each entry shows only when the role has its form. */
const CREATE = [
  { form: "new_order", title: "Order", icon: ShoppingBag, to: "/new-order" },
  { form: "product", title: "Product", icon: Package, to: "/products?new=1" },
  { form: "po", title: "Purchase order", icon: ClipboardCheck, to: "/purchases?new=1" },
  { form: "expense", title: "Expense", icon: Receipt, dialog: true },
  { form: "coupon", title: "Coupon", icon: Ticket, dialog: true },
  { form: "supplier", title: "Supplier", icon: Building2, dialog: true },
] as const;

function useNav() {
  const s = useSession();
  const groups = s.nav.map((g) => ({ ...g }));
  if (s.can.owner && s.brands.length > 1) {
    const i = groups.findIndex((g) => g.group === "Workspace");
    groups[i] = { ...groups[i], items: [...groups[i].items, { key: "portfolio", title: "All businesses", icon: "building-2" }] };
  }
  return groups;
}

export function Brand() {
  return <span className="flex min-w-0 items-center px-1"><Logo className="w-34" /></span>;
}

const link = "flex h-9 items-center gap-2.5 rounded-full px-3 text-base transition-colors hover:bg-sidebar-hover hover:text-sidebar-ink [&_svg]:size-4 [&_svg]:shrink-0";
function Entry({ item, slim }: { item: NavItem; slim?: boolean }) {
  const Icon = pageIcons[item.icon] ?? House;
  return <NavLink to={`/${item.key}`} title={slim ? item.title : undefined} aria-label={slim ? item.title : undefined}
    className={({ isActive }) => cx(link, slim && "justify-center", isActive ? "bg-sidebar-active font-medium text-sidebar-ink shadow-soft [&_svg]:text-accent-ink" : "text-sidebar-soft")}>
    <Icon aria-hidden />{!slim && <span className="truncate">{item.title}</span>}</NavLink>;
}
function Navigation({ slim }: { slim?: boolean }) {
  const groups = useNav();
  const page = useLocation().pathname.split("/")[1];
  const active = groups.find((g) => g.items.some((i) => i.key === page))?.group;
  const [open, setOpen] = useState<string[]>([]);
  useEffect(() => { if (active) setOpen((o) => (o.includes(active) ? o : [...o, active])); }, [active]);
  return (
    <nav aria-label="Pages" className="scroll-slim min-h-0 flex-1 overflow-y-auto px-2.5 pb-3">
      {groups.map((g) => {
        if (g.group === "Workspace" || slim)
          return <ul key={g.group} className={cx("space-y-px", slim && "mb-1 border-b pb-1 last:border-0")}>{g.items.map((i) => <li key={i.key}><Entry item={i} slim={slim} /></li>)}</ul>;
        const Icon = groupIcons[g.group], shown = open.includes(g.group);
        return <div key={g.group} className="mt-1"><button type="button" aria-expanded={shown} onClick={() => setOpen(shown ? open.filter((x) => x !== g.group) : [...open, g.group])}
          className={cx(link, "w-full", g.group === active ? "text-sidebar-ink" : "text-sidebar-soft")}><Icon aria-hidden /><span className="flex-1 truncate text-left">{g.group}</span><ChevronDown aria-hidden className={cx("transition-transform", !shown && "-rotate-90")} /></button>
          {shown && <ul className="my-1 ml-4.5 space-y-px border-l border-sidebar-line pl-2">{g.items.map((i) => <li key={i.key}><Entry item={i} /></li>)}</ul>}</div>;
      })}
    </nav>
  );
}

function Palette({ onClose, onCreate }: { onClose: () => void; onCreate: (form: string) => void }) {
  const go = useNavigate();
  const { forms, can } = useSession();
  const box = useRef<HTMLDialogElement>(null);
  const [text, setText] = useState("");
  const [at, setAt] = useState(0);
  useEffect(() => { if (!box.current!.open) box.current!.showModal(); }, []);
  const q = text.trim().toLowerCase();
  const found: { group: string; title: string; icon: ReactNode; run: () => void }[] = [];
  if (q && can.dispatch) found.push({ group: "Search", title: `Find orders for “${text.trim()}”`, icon: <Search />, run: () => go(`/orders?q=${encodeURIComponent(text.trim())}`) });
  if (q && forms.product) found.push({ group: "Search", title: `Find products for “${text.trim()}”`, icon: <Package />, run: () => go(`/products?q=${encodeURIComponent(text.trim())}`) });
  if (q && forms.customer) found.push({ group: "Search", title: `Find customers for “${text.trim()}”`, icon: <Search />, run: () => go(`/customers?q=${encodeURIComponent(text.trim())}`) });
  for (const c of CREATE) if (forms[c.form]) found.push({ group: "Actions", title: `Create ${c.title.toLowerCase()}`, icon: <c.icon />, run: () => ("to" in c ? go(c.to) : onCreate(c.form)) });
  for (const g of useNav()) for (const i of g.items) { const Icon = pageIcons[i.icon] ?? House; found.push({ group: g.group, title: i.title, icon: <Icon />, run: () => go(`/${i.key}`) }); }
  // Matching pages come first, then the searches.
  const rows = [...found.filter((r) => r.group !== "Search" && r.title.toLowerCase().includes(q)), ...found.filter((r) => r.group === "Search")];
  const pick = (r?: (typeof rows)[number]) => { if (r) { onClose(); r.run(); } };
  const keys = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") { e.preventDefault(); pick(rows[at]); }
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step && rows.length) {
      e.preventDefault();
      const next = (at + step + rows.length) % rows.length;
      setAt(next);
      document.getElementById(`palette-${next}`)?.scrollIntoView({ block: "nearest" });
    }
  };
  return (
    <dialog ref={box} aria-label="Search orders, pages and actions" onClose={onClose} onMouseDown={(e) => { if (e.target === box.current) onClose(); }}
      className="glass-float fixed top-[12dvh] left-1/2 w-[calc(100vw-1.5rem)] max-w-xl -translate-x-1/2 animate-pop-in overflow-hidden rounded-lg border shadow-pop">
      <input autoFocus role="combobox" aria-expanded aria-controls="palette" aria-activedescendant={`palette-${at}`} aria-label="Search orders, pages and actions" placeholder="Search orders, pages and actions" value={text}
        onChange={(e) => { setText(e.target.value); setAt(0); }} onKeyDown={keys} className="h-13 w-full border-b bg-transparent px-4 text-lg outline-none placeholder:text-ink-faint" />
      <div id="palette" role="listbox" aria-label="Results" className="scroll-slim max-h-[56dvh] overflow-y-auto p-2">
        {rows.map((r, i) => <div key={r.group + r.title}>{r.group !== rows[i - 1]?.group && <p className="px-2 pt-2 pb-1 text-xs text-ink-faint">{r.group}</p>}
          <button type="button" id={`palette-${i}`} role="option" aria-selected={i === at} tabIndex={-1} onPointerMove={() => setAt(i)} onClick={() => pick(r)}
            className={cx("flex h-9 w-full items-center gap-2.5 rounded-sm px-2 text-left text-base [&_svg]:size-4 [&_svg]:text-ink-faint", i === at && "bg-subtle")}>{r.icon}{r.title}</button></div>)}
        {!rows.length && <p className="py-8 text-center text-ink-soft">No results</p>}
      </div>
    </dialog>
  );
}

const themes: [Theme, string, typeof Sun][] = [["light", "Light", Sun], ["dark", "Dark", Moon], ["system", "System", Monitor]];

function useOnline() {
  const [online, set] = useState(navigator.onLine);
  useEffect(() => {
    const update = () => set(navigator.onLine);
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => { window.removeEventListener("online", update); window.removeEventListener("offline", update); };
  }, []);
  return online;
}

export function Shell() {
  const s = useSession();
  const reload = useReloadSession();
  const go = useNavigate();
  const place = useLocation();
  const [params, setParams] = useSearchParams();
  const [slim, setSlim] = useState(localStorage.getItem("oms-slim") === "1");
  const [drawer, setDrawer] = useState(false);
  const [palette, setPalette] = useState(false);
  const [creating, setCreating] = useState("");
  const [theme, setTheme] = useTheme();
  const online = useOnline();
  const items = useNav().flatMap((g) => g.items);
  const pick = (keys: string[], n: number) => keys.map((k) => items.find((i) => i.key === k)).filter((i) => i !== undefined).slice(0, n);
  const pills = pick(["overview", "work", "orders", "packing", "returns", "products", "exports", "shipping", "alerts"], 4);
  const dock = pick(["overview", "work", "orders", "packing", "shipping", "returns", "alerts", "security"], 4);
  const order = params.get("order");
  const closeOrder = () => setParams((old) => { const p = new URLSearchParams(old); p.delete("order"); return p; }, { replace: true });

  useEffect(() => setDrawer(false), [place.pathname]);
  useEffect(() => {
    const open = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette(true); } };
    const show = () => setPalette(true);
    window.addEventListener("keydown", open);
    window.addEventListener("oms:palette", show);
    return () => { window.removeEventListener("keydown", open); window.removeEventListener("oms:palette", show); };
  }, []);
  const send = async (path: string, body: object) => {
    try { await post(path, body); await reload(); go("/"); } catch (e) { toast(e instanceof ApiError ? e.message : "The request failed.", false); }
  };
  const create = CREATE.filter((c) => s.forms[c.form]);

  return (
    <div className="mx-auto flex min-h-dvh max-w-[1760px] gap-3 px-3">
      <a href="#content" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-full focus:bg-solid focus:px-4 focus:py-2">Skip to content</a>
      <aside className={cx("panel no-print sticky top-3 my-3 hidden h-[calc(100dvh-1.5rem)] shrink-0 flex-col bg-sidebar lg:flex", slim ? "w-17" : "w-63")}>
        <div className={cx("flex items-center justify-between gap-2 px-3 py-3", slim && "flex-col")}>{slim ? <Mark label="Go Gully" className="size-9" /> : <Brand />}
          <Button look="ghost" size="icon" aria-pressed={slim} aria-label={slim ? "Expand sidebar" : "Collapse sidebar"} onClick={() => { localStorage.setItem("oms-slim", slim ? "0" : "1"); setSlim(!slim); }}><PanelLeft /></Button></div>
        <Navigation slim={slim} />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="canvas-wash no-print sticky top-0 z-30 pt-3 pb-1"><div className="panel flex h-16 items-center gap-2 px-3">
          <span className="lg:hidden"><Mark label="Go Gully" className="size-9" /></span>
          <nav aria-label="Shortcuts" className="hidden gap-1.5 xl:flex">{pills.map((i) => { const Icon = pageIcons[i.icon] ?? House; return (
            <NavLink key={i.key} to={`/${i.key}`} className={({ isActive }) => cx("flex h-10 items-center gap-2 rounded-full px-4 text-base font-medium transition-colors [&_svg]:size-4", isActive ? "bg-accent-soft text-accent-ink ring-[1.5px] ring-accent" : "bg-raised shadow-soft hover:bg-subtle")}><Icon aria-hidden />{i.title}</NavLink>); })}</nav>
          <button type="button" className={round} aria-label="Search" title="Search (Ctrl K)" onClick={() => setPalette(true)}><Search className="size-4" /></button>
          <div className="ml-auto flex min-w-0 items-center gap-1.5">
            {s.brands.length > 1 ? <Menu label={`Business: ${s.brand.name}`} className="flex h-10 min-w-0 items-center gap-2 rounded-full border border-dashed border-line-strong px-3.5 text-sm text-ink-soft hover:bg-subtle" trigger={<><span className="truncate">{s.brand.name}</span><ChevronDown className="size-3.5 shrink-0" /></>}>
              <MenuLabel>Switch business</MenuLabel>{s.brands.map((b) => <MenuItem key={b.slug} checked={b.slug === s.brand.slug} onClick={() => { if (b.slug !== s.brand.slug) void send("brand", { brand: b.slug }); }}><Store />{b.name}{b.slug === s.brand.slug && <Tick className="ml-auto" />}</MenuItem>)}</Menu>
              : <span className="hidden truncate px-2 text-sm text-ink-soft sm:block">{s.brand.name}</span>}
            {create.length > 0 && <Menu label="Create" className="hidden h-10 items-center gap-2 rounded-full bg-accent px-4 font-medium text-accent-fg shadow-soft hover:bg-accent-hover sm:flex" trigger={<><Plus className="size-4" />Create</>}>
              {create.map((c) => "to" in c ? <MenuItem key={c.form} to={c.to}><c.icon />{c.title}</MenuItem> : <MenuItem key={c.form} onClick={() => setCreating(c.form)}><c.icon />{c.title}</MenuItem>)}</Menu>}
            <span className="hidden sm:block"><Menu label="Change theme" title="Change theme" className={round} trigger={<><Sun className="size-4 dark:hidden" /><Moon className="hidden size-4 dark:block" /></>}>
              {themes.map(([k, text, Icon]) => <MenuItem key={k} checked={theme === k} onClick={() => setTheme(k)}><Icon />{text}{theme === k && <Tick className="ml-auto" />}</MenuItem>)}</Menu></span>
            <NavLink to="/alerts" className={round} aria-label={`Notifications, ${s.unread} unread`}><Bell className="size-4.5" />{s.unread > 0 && <span aria-hidden className="tabular absolute -top-1 -right-1 grid h-4 min-w-4 place-items-center rounded-full bg-danger px-1 text-2xs font-medium text-white dark:text-canvas">{s.unread > 99 ? "99+" : s.unread}</span>}</NavLink>
            <Menu label={`Account menu: ${s.name}`} className="shrink-0 rounded-full shadow-soft" trigger={<Avatar name={s.name} className="size-10 text-sm" />}>
              <div className="px-2 py-1.5"><p className="font-medium">{s.name}</p><p className="text-xs text-ink-soft">{s.role} · {s.brand.name}</p></div>
              <MenuItem to="/security"><ShieldCheck />Security</MenuItem>
              <div className="sm:hidden">{themes.map(([k, text, Icon]) => <MenuItem key={k} checked={theme === k} onClick={() => setTheme(k)}><Icon />{text}</MenuItem>)}</div>
              {s.storefront && <MenuItem href={s.storefront}><Store />Open website</MenuItem>}
              <MenuItem onClick={() => void send("logout", {})}><LogOut />Sign out</MenuItem></Menu>
          </div></div></header>
        {!online && <p role="status" className="mt-2 rounded-md bg-warning-soft px-4 py-2.5 font-medium text-warning-ink">You are offline. Changes are paused until the connection returns.</p>}
        <main id="content" tabIndex={-1} className="w-full flex-1 px-1 pt-5 pb-24 outline-none sm:px-2 lg:pb-6"><Outlet /></main>
      </div>
      <nav aria-label="Main" className="panel glass-float no-print fixed inset-x-3 bottom-[calc(0.75rem+env(safe-area-inset-bottom))] z-40 flex h-15 px-2 shadow-pop lg:hidden">
        {dock.map((i) => { const Icon = pageIcons[i.icon] ?? House; return <NavLink key={i.key} to={`/${i.key}`} className={({ isActive }) => cx("flex h-full flex-1 flex-col items-center justify-center gap-0.5 text-2xs", isActive ? "font-medium text-accent-ink" : "text-ink-soft")}><Icon className="size-5" /><span className="max-w-full truncate">{i.title.length > 9 ? i.title.split(" ")[0] : i.title}</span></NavLink>; })}
        <button type="button" aria-haspopup="dialog" aria-expanded={drawer} onClick={() => setDrawer(true)} className="flex h-full flex-1 flex-col items-center justify-center gap-0.5 text-2xs text-ink-soft"><MenuIcon className="size-5" />More</button></nav>
      {drawer && <Drawer onClose={() => setDrawer(false)} />}
      {palette && <Palette onClose={() => setPalette(false)} onCreate={setCreating} />}
      {creating && <Modal title={`Create ${CREATE.find((c) => c.form === creating)!.title.toLowerCase()}`} onClose={() => setCreating("")}><ActionForm name={creating} onDone={() => setCreating("")} defaults={{ spent: iso(new Date()) }} /></Modal>}
      {order && <OrderPanel id={order} onClose={closeOrder} />}
    </div>
  );
}
function Drawer({ onClose }: { onClose: () => void }) {
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (!box.current!.open) box.current!.showModal(); }, []);
  return <dialog ref={box} aria-label="All pages" onClose={onClose} onMouseDown={(e) => { if (e.target === box.current) onClose(); }} className="fixed inset-y-0 left-0 h-dvh w-[min(20rem,88vw)] p-3">
    <div className="flex h-full animate-pop-in flex-col rounded-lg border bg-solid shadow-pop"><div className="flex items-center justify-between p-3"><Brand /><Button look="ghost" size="icon" aria-label="Close" onClick={onClose}><X /></Button></div><Navigation /></div></dialog>;
}
