import { ArrowRight, ChevronRight } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import photo from "./assets/jump.webp";
import { ApiError, post, type Row, useGet } from "./api";
import { input, Labelled } from "./form";
import { Logo } from "./logo";
import { useReloadSession, useSession } from "./session";
import { Avatar, Button, cx, Loaded, toast } from "./ui";

/** Send one sign-in step, then ask the server which step comes next. */
function useStep(path: string) {
  const reload = useReloadSession();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const send = async (body: object): Promise<Row | null> => {
    setBusy(true);
    setError("");
    try { const data = await post(path, body); if (!data.codes?.length) await reload(); return data; }
    catch (e) { setError(e instanceof ApiError ? e.message : "The request failed. Try again."); return null; }
    finally { setBusy(false); }
  };
  return { send, busy, error };
}
const read = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); return Object.fromEntries(new FormData(e.currentTarget)); };
const Problem = ({ text }: { text: string }) => (text ? <p role="alert" className="text-sm text-danger-ink">{text}</p> : null);
const Text = ({ label, name, ...rest }: { label: string; name: string } & React.InputHTMLAttributes<HTMLInputElement>) =>
  <Labelled label={label}>{(id) => <input id={id} name={name} required className={cx(input, "h-10")} {...rest} />}</Labelled>;

const Sticker = () => <svg aria-hidden viewBox="0 0 120 120" className="absolute right-[6%] bottom-[12%] z-1 w-[20%] max-w-36 rotate-12 drop-shadow-[3px_4px_0_#101011]" stroke="#0f0f10">
  <path fill="#ff6b1a" strokeWidth="2.5" strokeLinejoin="round" d="M60 3 70 17 85 9 88 26 105 25 100 42 117 49 104 61 116 75 98 79 102 98 83 96 79 114 65 104 53 118 45 101 27 109 26 91 8 90 15 72 2 62 16 51 6 35 24 32 23 14 41 21 47 5 58 15Z" />
  <path fill="none" strokeWidth="5.5" strokeLinecap="round" d="m40 40 11 13m-13 0 15-14m15 0 12 13m-13 1 14-14M32 65c12 31 45 32 56-2m-61 5 9-6m48-1 9 5" /></svg>;
/** The pages before the dashboard. They wear the look of the GoGully website, always in light colours. */
function Frame({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) {
  return (
    <main className="gate grid min-h-dvh lg:grid-cols-[minmax(0,11fr)_minmax(0,9fr)]">
      <aside className="relative m-4 hidden flex-col overflow-hidden rounded-[28px] bg-[#c5b5ff] p-10 lg:flex xl:p-14">
        <Logo className="w-44" />
        <p className="mt-auto flex items-center gap-2.5 text-xs font-bold tracking-[0.12em] uppercase"><svg aria-hidden viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="3.6"><path d="M12 0v24M0 12h24M3.5 3.5l17 17m0-17-17 17" /></svg>GoGully · Team</p>
        <p className="shout relative z-1 mt-5 text-[clamp(2.75rem,5.4vw,5.75rem)] leading-[0.98]">Pack it.<span className="tape">Ship it.</span></p>
        <p className="mt-10 mb-auto max-w-[24ch] text-lg leading-snug font-medium">Orders, stock, delivery and money in one place.</p>
        <img src={photo} alt="" width={704} height={982} className="absolute -right-[4%] bottom-[2%] h-[62%] w-auto max-w-none xl:h-[74%]" /><Sticker />
        <p className="relative z-1 text-sm">Only your team can sign in.</p>
      </aside>
      <div className="flex flex-col">
        <div className="flex h-24 items-center justify-center bg-[#c5b5ff] lg:hidden"><Logo className="w-40" /></div>
        <div className="flex flex-1 items-start justify-center px-5 py-10 sm:items-center"><div className="w-full max-w-md">
          <h1 className="shout text-2xl leading-tight sm:text-3xl">{title}</h1>
          {sub && <p className="mt-3 text-lg text-ink-soft">{sub}</p>}<div className="mt-8">{children}</div></div></div></div>
    </main>
  );
}
function SignOut() {
  const { send } = useStep("logout");
  return <Button look="ghost" size="md" onClick={() => void send({})}>Sign out</Button>;
}

export function PasswordForm({ onDone }: { onDone?: () => void }) {
  const { send, busy, error } = useStep("password");
  return <form className="space-y-4" onSubmit={async (e) => { const done = await send(read(e)); if (done) { toast(done.message); onDone?.(); } }}>
    <Text label="Current password" name="old" type="password" autoComplete="current-password" />
    <Text label="New password" name="new" type="password" autoComplete="new-password" />
    <Text label="New password again" name="again" type="password" autoComplete="new-password" />
    <Problem text={error} /><Button type="submit" look="primary" size="lg" busy={busy}>Change password</Button></form>;
}
export function FactorForm() {
  const from = useGet("factor/setup");
  const { send, busy, error } = useStep("factor");
  const reload = useReloadSession();
  const [codes, setCodes] = useState<string[]>([]);
  if (codes.length) return <div className="space-y-4"><p className="font-medium">Save these recovery codes now. They are shown once.</p>
    <ul className="grid grid-cols-2 gap-2 rounded-md border bg-raised p-4 font-mono text-sm">{codes.map((c) => <li key={c}>{c}</li>)}</ul>
    <Button look="primary" size="lg" onClick={() => { setCodes([]); from.reload(); void reload(); }}>I saved the codes</Button></div>;
  return <Loaded from={from}>{(d) => <form className="space-y-4" onSubmit={async (e) => {
    const form = e.currentTarget, done = await send(read(e));
    if (!done) return;
    form.reset();
    if (done.codes.length) setCodes(done.codes); else { toast("Two-factor authentication is off."); from.reload(); }
  }}>
    {d.enabled ? <p>Two-factor authentication is on. Enter your password and a code to turn it off.</p> : <>
      <p>Scan this code with an authenticator app. Then enter the 6-digit code it shows.</p>
      <img src={`data:image/svg+xml;utf8,${encodeURIComponent(d.qr)}`} alt="Code for the authenticator app" className="size-44 rounded-md border bg-white p-2" />
      <p className="text-sm text-ink-soft">Cannot scan it? Enter this key: <code className="break-all text-ink">{d.secret}</code></p></>}
    <Text label="Password" name="password" type="password" autoComplete="current-password" />
    <Text label="Authenticator code" name="code" inputMode="numeric" autoComplete="one-time-code" maxLength={32} />
    <Problem text={error} /><Button type="submit" look={d.enabled ? "danger" : "primary"} size="lg" busy={busy}>{d.enabled ? "Turn off" : "Turn on"}</Button></form>}</Loaded>;
}

function SignIn() {
  const { send, busy, error } = useStep("login");
  const [shown, setShown] = useState(false);
  return <Frame title="Sign in" sub="Use your staff or owner account."><form className="space-y-4" onSubmit={(e) => void send(read(e))}>
    <Text label="Username" name="username" autoComplete="username" autoCapitalize="none" autoFocus maxLength={150} />
    <div className="relative"><Text label="Password" name="password" type={shown ? "text" : "password"} autoComplete="current-password" />
      <button type="button" aria-pressed={shown} onClick={() => setShown(!shown)} className="absolute top-0 right-0 text-sm font-medium text-ink-soft underline underline-offset-4 hover:text-ink">{shown ? "Hide" : "Show"}</button></div>
    <Problem text={error} /><Button type="submit" look="primary" size="lg" busy={busy} className="w-full">Sign in{!busy && <ArrowRight aria-hidden />}</Button>
    <p className="text-sm text-ink-soft">Forgot your password? Ask the owner for a new one.</p></form></Frame>;
}
function Code() {
  const { send, busy, error } = useStep("login");
  return <Frame title="Enter your code" sub="Use your authenticator app or one recovery code."><form className="space-y-4" onSubmit={(e) => void send(read(e))}>
    <Text label="Code" name="code" inputMode="text" autoComplete="one-time-code" autoFocus maxLength={32} /><Problem text={error} />
    <div className="flex gap-2"><Button type="submit" look="primary" size="lg" busy={busy}>Continue</Button><Button look="ghost" size="lg" onClick={() => void send({ restart: true })}>Use another account</Button></div></form></Frame>;
}
function Brands() {
  const { brands, name } = useSession();
  const { send, busy, error } = useStep("brand");
  return <Frame title="Choose a business" sub={brands.length ? `Signed in as ${name}.` : "Your account has no active business. Ask the owner for access."}>
    <ul className="space-y-2">{brands.map((b) => <li key={b.slug}><button type="button" disabled={busy} onClick={() => void send({ brand: b.slug })} className="flex w-full items-center gap-3 rounded-md border bg-raised px-4 py-3 text-left shadow-soft transition-colors hover:bg-subtle">
      <Avatar name={b.name} className="size-10 text-sm" /><span className="flex-1 font-medium">{b.name}</span><ChevronRight className="size-4 text-ink-faint" aria-hidden /></button></li>)}</ul><Problem text={error} /><div className="mt-4"><SignOut /></div></Frame>;
}

export function Gate({ children }: { children: ReactNode }) {
  const { stage } = useSession();
  switch (stage) {
    case "signed_out": return <SignIn />;
    case "code": return <Code />;
    case "brand": return <Brands />;
    case "password": return <Frame title="Choose a new password" sub="Your first password works only once."><PasswordForm /><div className="mt-2"><SignOut /></div></Frame>;
    case "factor": return <Frame title="Protect your account" sub="Owners need two-factor authentication."><FactorForm /><div className="mt-2"><SignOut /></div></Frame>;
    default: return children;
  }
}
