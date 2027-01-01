import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import { Gate } from "./auth";
import * as customers from "./pages/customers";
import * as money from "./pages/money";
import * as orders from "./pages/orders";
import * as overview from "./pages/overview";
import * as settings from "./pages/settings";
import * as stock from "./pages/stock";
import { SessionProvider, useSession } from "./session";
import { Shell } from "./shell";
import "./styles.css";
import { applyTheme } from "./theme";
import { Failure, Toasts } from "./ui";

applyTheme();
navigator.serviceWorker?.register("/sw.js").catch(() => {});

// The keys match PAGES in apps/dashboard/pages.py.
const pages = {
  overview: overview.Overview, work: overview.Work, alerts: settings.Alerts, orders: orders.Orders, risk: orders.Risk,
  packing: orders.Packing, shipping: orders.Shipping, ndr: orders.Ndr, returns: orders.Returns, couriers: orders.Couriers,
  "new-order": orders.NewOrder, "private-orders": orders.PrivateOrders, products: stock.Products, warehouse: stock.Warehouse, movements: stock.Movements,
  forecast: stock.Forecast, suppliers: stock.Suppliers, purchases: stock.Purchases, customers: customers.Customers,
  messages: customers.Messages, recovery: customers.Recovery, coupons: customers.Coupons, reviews: customers.Reviews,
  payments: money.Payments, finance: money.Finance, costs: money.Costs, expenses: money.Expenses, capital: money.Capital, profit: money.Profit,
  gst: money.Gst, portfolio: money.Portfolio, daily: settings.Daily, performance: settings.Performance,
  exports: settings.Exports, team: settings.Team, activity: settings.ActivityLog, security: settings.Security,
  mobile: settings.Mobile,
};

function Pages() {
  const s = useSession();
  // A new business starts with fresh pages. No row of the old one can stay visible.
  return (
    <Routes key={s.brand.slug}>
      <Route element={<Shell />}>
        <Route index element={<Navigate to={`/${s.home}`} replace />} />
        {Object.entries(pages).map(([path, Page]) => <Route key={path} path={path} element={<Page />} />)}
        <Route path="*" element={<Failure message="This page does not exist." />} />
      </Route>
    </Routes>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter basename="/app">
      <SessionProvider waiting={(error, retry) => <main className="mx-auto max-w-lg px-4 pt-[30dvh]">{error ? <Failure message={error} retry={retry} /> : <p role="status" className="text-center text-ink-soft">Loading…</p>}</main>}>
        <Gate><Pages /></Gate>
      </SessionProvider>
      <Toasts />
    </BrowserRouter>
  </StrictMode>,
);
