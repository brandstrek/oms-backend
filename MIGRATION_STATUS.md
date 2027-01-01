# Migration status

Last updated: 30 December 2026. Start here to continue the work.

**State:** the application is complete except for SMS, which is not connected, and the keys for Razorpay and NimbusPost. The simulated services were removed. Items that could not be checked on the development computer are listed below. Nothing is deployed, and no production data was used.

## Latest results

| Check | Result |
| --- | --- |
| `pytest` | 163 passed |
| `pytest -m browser -n 2` (Chrome) | 12 passed |
| GoGully website tests, with `tests/shop_server.py` | 153 passed, 3 skipped |
| `mypy`, `ruff`, `makemigrations --check` | Clean |
| `check --deploy` with production settings | No deployment warnings |
| OpenAPI validation | Clean |
| All pages in Chrome at 1440, 820 and 390 px | No script errors and no sideways scrolling |
| Backup and restore of GoGully sample data | 38 tables identical |
| Pages with 5,000 orders in one brand | Most under 1 second. Overview and Customers took up to 2.6 seconds when the computer was busy |
| `docker compose config` | Valid. The image was not built |

## Phases

| Phase | Completed | Main files | Database changes | Open |
| --- | --- | --- | --- | --- |
| 1 Audit | Legacy code read, built and tested | `docs/existing-system-audit.md` | None | |
| 2 Foundation | Settings, logging, checks | `config/`, `core/` | None | |
| 3 Databases | Router, one database per brand | `core/tenancy.py`, `apps/brands` | Control tables | |
| 4 Access | Accounts, roles, 2FA, limits | `apps/accounts` | `accounts` 0001 and 0002 | |
| 5 Products and stock | Catalogue, bins, purchasing | `apps/catalog`, `inventory`, `purchasing` | Their 0001 | |
| 6 Storefront API | Compatible and v1 endpoints | `apps/storefront_api` | None | |
| 7 Orders and payments | Four states, ledger, reservations | `apps/orders`, `payments`, `customers` | Their 0001 | Live Razorpay |
| 8 Shipping | Courier rules, booking, NDR, RTO | `apps/shipments`, `integrations`, `returns` | Their 0001 | Live NimbusPost |
| 9 Finance | Settlement, expenses, profit, tax | `apps/settlements`, `finance`, `analytics` | Their 0001 | |
| 10 Dashboards | 36 pages, exports, documents | `apps/dashboard`, `invoices`, `frontend/` | `audit` 0001 and 0002 | |
| 11 Mobile | Install, push, camera, offline notice | `frontend/`, `templates/sw.js`, `apps/notifications` | Its 0001 | Real phones |
| 12 Rehearsals | Import with dry run, from both databases | `import_legacy` | None | Copy of real data |
| 13 Tests | Rules, access, API, browser | `tests/` | None | |
| 14 Deployment files | Image, Compose, CI, backup commands | `docker/`, `.github/`, `core/postgres.py` | None | Build and run them |
| 15 Parity | Compared feature by feature | `docs/feature-parity-matrix.md` | None | |

## React dashboard

| Part | Files |
| --- | --- |
| JSON API with the same pages, actions and role checks | `apps/dashboard/api.py`, `encode.py`, `access.py` |
| React app: 36 pages, light and dark, desktop to phone | `frontend/src/` |
| Tests | `tests/test_api.py`, `tests/test_browser.py` |

- It opens at `/app/`; `/` leads there.
- Colours, type, spacing, icons and layout follow https://xhr.brandstrekcoders.com. The content is that of the OMS.
- Database changes: none.
- The local copy of the old Next.js system was removed on request. The tests that compared both systems were removed with it. Its source stays on GitHub.

## GoGully only

- The owner decided to finish GoGully first. Fashion and Cookies were removed from the settings, sample data and documents.
- The template dashboard, its scripts, styles and build tools were removed. The React dashboard replaces it.
- The checks from its tests moved to `tests/test_api.py`, `test_files.py` and `test_operations.py`.
- Database changes: none. The databases of other brands, where they exist, are not touched.

## Overview and real mode

- The overview was rebuilt from the owner's spreadsheet dashboard. The formulas are in `docs/metrics.md`.
- All simulated payments, couriers, messages, settlements and sample data were removed from both projects.
- New: orders entered by staff, free orders, bookings entered by hand, owner money, GST details, `load_catalogue`.
- Database changes: `customers` 0003, `finance` 0002, `notifications` 0002, `orders` 0002, `payments` 0002, `shipments` 0002.
- The daily address changed from `/api/demo-close` to `/api/cron/daily`.

## Website payment page

- The website checkout has two steps: delivery at `/checkout`, then payment at `/checkout/payment`.
- `apps/integrations/razorpay.py` connects Razorpay. Tests use a stand-in for its servers.
- Database changes: none.

## GoGully look and overview charts

- The dashboard uses the GoGully logo, app icons and name. The sign-in pages follow the style of the GoGully website.
- The overview has new charts: payment type, order pipeline, delivery results, sales to profit and expenses by category.
- Database changes: none.

## NimbusPost

- `apps/integrations/nimbuspost.py` connects Partner API v2: prices, booking, cancelling, pickup, labels, failed deliveries and tracking.
- Bookings need `NIMBUS_LIVE=yes`. Tests use a stand-in for its servers. No call with a real key has been made.
- Database changes: `shipments` 0003.

## Lost parcels and private links

- A parcel that the courier lost, damaged or cancelled raises an alert and a push notice. Staff can close it as lost.
- `apps/orders/invitations.py` replaces the private COD links of the earlier OMS.
- Database changes: `orders` 0003.

## GoGully website

- The website is a separate Next.js project in `../gogully`. It uses this OMS through `/api/channel` and `/api/store`.
- `npm run test:oms` in that project passes against this OMS: catalogue, photos, orders, staff steps, invoice, tracking and review.
- Private order links (`pilotShop`) work with this OMS.
- The live website still uses the earlier OMS. Nothing was deployed.

## Faults found and fixed during testing

1. After a rejected scan, the next correct scan was also shown as rejected. The one-time form key returned the old answer. Rejected scans no longer use up the key, and a used key now refuses a different entry.
2. COD review took 5 seconds with 5,000 orders. It loaded each customer's whole history.
3. The development server used up the database connections. It now closes them after each request.
4. The container health check used a host name that production refuses.

## Next

Follow the unchecked items in [docs/production-readiness.md](docs/production-readiness.md), from the top.
