# GoGully OMS

Order, stock, delivery and finance management for GoGully: a Django backend and a React dashboard. Online payment works with Razorpay keys. Courier prices, booking and tracking work with NimbusPost keys. SMS is not connected yet. See [Connections](#connections).

## Structure

```
config/            Settings for each environment, addresses, Celery
core/              Shared rules: brand database, money, errors, jobs, health check
apps/
  accounts/        Users, sign-in, two-factor
  brands/          Business record, roles, database commands, import of old data
  catalog/         Products, coupons, reviews, first catalogue
  inventory/       Stock, locations, stock history
  purchasing/      Suppliers and purchase orders
  customers/       Customers
  orders/          Orders and their states
  payments/        Payment ledger
  shipments/       Couriers, packing, tracking, failed delivery
  returns/         Returns, exchanges, refunds
  settlements/     COD from couriers
  finance/         Expenses, owner money, GST details, daily close
  analytics/       Overview and reports
  invoices/        Invoice, label, slip and barcode files
  notifications/   Alerts, messages, push
  integrations/    Where Razorpay, NimbusPost and SMS connect
  audit/           Activity history
  dashboard/       API for the React dashboard
  storefront_api/  API for the GoGully website
frontend/          React dashboard
tests/  docs/  docker/
```

## Install

You need Python 3.13 or 3.14, [uv](https://docs.astral.sh/uv/), Node 24 and PostgreSQL. Redis is optional in development: without it, background jobs run inside the request.

```
uv sync
cd frontend && npm ci && npm run build && cd ..
```

Set `DEV_POSTGRES` to a server where your account may create databases. The default is `postgresql://oms:oms@127.0.0.1:5432`.

```
uv run python manage.py create_databases
uv run python manage.py migrate_all
uv run python manage.py load_catalogue
uv run python manage.py create_owner owner
uv run python manage.py runserver
```

Open http://127.0.0.1:8000. `create_owner` asks for a password. `load_catalogue` creates the GoGully products with no stock.

Before the figures on the overview are right, the owner must enter:

1. Opening stock and unit costs, or purchase orders with their receipts.
2. Money put into the business, under Owner money.
3. Expenses.
4. The GSTIN, if the business has one. Without it, invoices are plain and show no tax.

The owner can create staff under Staff access.

With Docker, run `docker compose up --build`, then `docker compose exec web python manage.py load_catalogue` and `docker compose exec web python manage.py create_owner owner`.

## Connections

| Service | Connect it in | Until then |
| --- | --- | --- |
| SMS | `apps/integrations/sms.py`, `sms_gateway()` | Messages are saved and marked as not sent |

### Razorpay

Without keys, the website shows the payment page but takes no payments. Staff enter phone and chat orders under New order. To take test payments on this computer:

1. In the Razorpay dashboard, switch to Test Mode and create a key under Account & Settings > API Keys.
2. Create the file `.env.local` in this folder. Git ignores it. Add two lines:

   ```
   RAZORPAY_KEY_ID=rzp_test_...
   RAZORPAY_KEY_SECRET=...
   ```

3. Restart the application.

On a public server, also create a webhook for `https://<OMS address>/api/webhooks/razorpay/gogully` with the event `payment.captured`, and set `RAZORPAY_WEBHOOK_SECRET`. It completes orders when a shopper closes the page right after paying.

Live keys take real money. The application refuses them until `RAZORPAY_LIVE=yes`.

### NimbusPost

Without keys, staff book on the courier's site and enter the AWB and fee. The client is `apps/integrations/nimbuspost.py` and uses [Partner API v2](https://api-v2.nimbuspost.com/docs/reference/v2).

1. In the NimbusPost B2C panel, open Settings > API Keys. Create a separate key for this OMS with the role admin. Leave customer data off. Do not rotate the key of another system.
2. Add `NIMBUS_API_KEY=npk_...` and `NIMBUS_API_SECRET=...` to `.env.local`. Set `NIMBUS_WAREHOUSE` only if the primary warehouse is not the pickup place.
3. Restart the application. Press **Check NimbusPost connection** on the Couriers page.

Prices and tracking work now. NimbusPost has no test mode: each booking charges the wallet and calls the courier. Booking stays off until `NIMBUS_LIVE=yes`.

Before each booking, the application looks for an active booking of the same order. A lost reply therefore never causes a second charge. Celery beat reads the tracking every 30 minutes. Without it, press **Update tracking** on the Shipping page.

### SMS

`sms_gateway()` returns `None` today. Write a class with the methods listed in the same file and return it. `tests/fakes.py` has an example. Keep keys in environment variables.

### Private order links

The owner creates a link under Orders > Private orders for one customer and one item. The customer pays in full on delivery. A link works once, for 48 hours, and only with the invited mobile number. It opens the website at `STOREFRONT_URL`.

## Connect the website

The GoGully website is a separate Next.js project in `../gogully`. Its `.env.local` needs `OMS_URL=http://127.0.0.1:8000` and the same `OMS_CHANNEL_KEY` as this project. In development the key is preset in `config/settings/development.py`. In production, set a private random key on both servers.

## Test

| Command | Checks |
| --- | --- |
| `uv run pytest -n 2` | Rules, access, API, backup |
| `uv run pytest -m browser -n 2` | Real workflows in Chrome |
| `uv run mypy .` and `uv run ruff check .` | Types and style |

Tests create and remove their own databases on `DEV_POSTGRES`. Set `PG_BIN` if `pg_dump` is not on the path; otherwise the backup test is skipped.

The website's own tests need an OMS that accepts test payments. `uv run python -m tests.shop_server 8000` starts this project with a stand-in for Razorpay. It resets the stock, so use it only with a separate test database.

## Work on the dashboard

The React code is in `frontend/`. Keep Django running on port 8000, then:

```
cd frontend
npm run dev
```

Open http://127.0.0.1:5173/app/. Changes show at once. Set `DJANGO_URL` when Django uses another address. Run `npm run build` before the browser tests: they use the built files.

## Change something

- **A button:** add a service function, then one entry in `apps/dashboard/actions.py`.
- **A page:** add a function and a `PAGES` entry in `apps/dashboard/pages.py`, then a component in `frontend/src/pages/` and its entry in `frontend/src/main.tsx`. A new kind of record also needs its fields in `apps/dashboard/encode.py`.
- **A style:** edit `frontend/src/styles.css` or `frontend/src/ui.tsx`.
- **Another brand:** see [database design](docs/database-design.md#adding-a-brand).

Write brand data only inside `use_brand(...)`. Put every write in a service.

## Read more

[Architecture](docs/architecture.md) · [Database](docs/database-design.md) · [API](docs/api-contracts.md) · [Metrics](docs/metrics.md) · [Security](docs/security-design.md) · [Deployment](docs/deployment-plan.md) · [Backup](docs/backup-and-recovery.md) · [Migration](docs/migration-plan.md) · [Parity report](docs/feature-parity-matrix.md) · [Readiness](docs/production-readiness.md) · [Audit of the old system](docs/existing-system-audit.md) · [Website content](docs/cms.md) · [Status](MIGRATION_STATUS.md)
