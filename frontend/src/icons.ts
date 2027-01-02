import {
  ArrowLeftRight, Bell, Building2, Calculator, CalendarDays, ChartLine, ChartPie, ClipboardCheck, ClipboardList,
  Contact, CreditCard, Download, FileSpreadsheet, Globe, History, House, Landmark, Link2, List, type LucideIcon, MessageCircle, Package,
  Receipt, Route, ScanBarcode, Settings, ShieldAlert, ShieldCheck, ShoppingBag, ShoppingCart, Smartphone, Star,
  Ticket, Timer, TriangleAlert, Truck, Undo2, Users, Wallet, Warehouse,
} from "lucide-react";

/** Names used by PAGES in apps/dashboard/pages.py. */
export const pageIcons: Record<string, LucideIcon> = {
  "layout-dashboard": House, "clipboard-list": ClipboardList, bell: Bell, "shopping-bag": ShoppingBag,
  "shield-alert": ShieldAlert, "scan-barcode": ScanBarcode, truck: Truck, "triangle-alert": TriangleAlert,
  "undo-2": Undo2, route: Route, "shopping-cart": ShoppingCart, package: Package, warehouse: Warehouse,
  "arrow-left-right": ArrowLeftRight, "chart-line": ChartLine, "building-2": Building2,
  "clipboard-check": ClipboardCheck, contact: Contact, "message-circle": MessageCircle, history: History,
  ticket: Ticket, star: Star, "credit-card": CreditCard, wallet: Wallet, landmark: Landmark, calculator: Calculator, receipt: Receipt,
  "chart-pie": ChartPie, "file-spreadsheet": FileSpreadsheet, "calendar-days": CalendarDays, timer: Timer,
  download: Download, users: Users, list: List, link: Link2, "shield-check": ShieldCheck, smartphone: Smartphone,
};
export const groupIcons: Record<string, LucideIcon> = {
  Website: Globe, Orders: ShoppingBag, Shipping: Truck, Warehouse, Customers: Contact, Finance: Wallet, Reports: ChartLine, Settings,
};
