import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { ApiError, get, type Row, setToken } from "./api";

export type FieldSpec = {
  name: string; label: string; required: boolean; placeholder: string;
  type: "text" | "number" | "date" | "email" | "select" | "multiple" | "checkbox" | "textarea" | "hidden";
  choices?: [string, string][]; min?: number; max?: number; minLength?: number; maxLength?: number;
};
export type FormSpec = { label: string; confirm: string; danger: boolean; fields: FieldSpec[] };
export type NavItem = { key: string; title: string; icon: string };
export type Session = {
  stage: "signed_out" | "code" | "brand" | "password" | "factor" | "ready";
  csrf: string; name: string; username: string; role: string; home: string; storefront: string; unread: number;
  brand: { slug: string; name: string }; brands: { slug: string; name: string }[];
  can: { owner: boolean; dispatch: boolean; returns: boolean };
  nav: { group: string; items: NavItem[] }[]; forms: Record<string, FormSpec>;
};

const Context = createContext<{ session: Session; reload: () => Promise<void> } | null>(null);
export const useSession = () => useContext(Context)!.session;
export const useReloadSession = () => useContext(Context)!.reload;

export function SessionProvider({ children, waiting }: {
  children: ReactNode; waiting: (error: string, retry: () => void) => ReactNode;
}) {
  const [session, setSession] = useState<Session>();
  const [error, setError] = useState("");
  const reload = useCallback(async () => {
    try {
      const data = (await get("session")) as Row as Session;
      setToken(data.csrf);
      setSession(data);
      setError("");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The app could not start.");
    }
  }, []);
  useEffect(() => {
    void reload();
    const events = ["oms:refresh", "oms:signed-out"];
    events.forEach((n) => window.addEventListener(n, reload));
    return () => events.forEach((n) => window.removeEventListener(n, reload));
  }, [reload]);
  if (!session) return waiting(error, reload);
  return <Context value={{ session, reload }}>{children}</Context>;
}
