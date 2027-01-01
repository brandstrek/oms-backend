# Feature parity report

"Before" describes the Next.js system. "Now" describes this project. This project has no simulated providers.

| Feature | Before | Now | Proof |
| --- | --- | --- | --- |
| Overview, date ranges, combined view | Implemented | Rebuilt: closing balance, confirmed sales and profit, supplier dues, stock, expenses and sales by month and year | overview tests |
| Order list, filters, details, bulk steps | Implemented | Implemented, with saved filters | browser tests |
| Order states | Partially implemented | Implemented: four separate states with history | order tests |
| Checkout, COD advance, coupons, drafts | Implemented | Implemented. **Closed until Razorpay keys are set** | API and website tests |
| Payments, refunds, reversals | Simulated | Implemented, on an append-only ledger. Staff record refunds they have paid | order tests |
| Razorpay | Partially implemented (off in demo) | Implemented, with webhook. **Needs keys. Not yet tried with a Razorpay account** | Razorpay tests with a stand-in server |
| Courier rules, comparison, override, weight | Simulated | Rules use NimbusPost prices. Staff can enter a booking by hand | order tests |
| NimbusPost | Partially implemented (off in demo) | Implemented. Needs keys, and `NIMBUS_LIVE=yes` for bookings | `test_nimbuspost.py` |
| Automatic messages | Simulated | Saved, not sent. **SMS is not connected** | connection tests |
| Private order links | Implemented | Implemented | private order tests |
| AWB, labels, packing slip, pickup, tracking | Simulated | Implemented with an AWB entered by staff | document tests |
| Delivery failure, retry, return to origin | Implemented | Implemented | API tests |
| Returns, exchange, inspection, damaged stock | Implemented | Implemented | order tests |
| COD settlement, statement import, mismatch | Simulated | Implemented, plus late-settlement count | order tests |
| Products, photos, archive, low stock | Implemented | Implemented, with WebP and thumbnails | API and file tests |
| Bins, transfers, stock history, corrections | Implemented | Implemented, with a damaged-stock balance | order tests |
| Barcodes, scanning, required scanning | Implemented | Implemented | browser tests. **Camera not tested on a phone** |
| Suppliers, purchase orders, receipts, payments | Implemented | Implemented, with payment reversal and cost history | API and file tests |
| Expenses, profit and loss, margins, GST | GST was a demo | Implemented, with owner money. Tax invoices only with a GSTIN | order and overview tests |
| Daily close | Implemented | Implemented, by Celery or the same cron URL | API and file tests |
| Forecast, COD risk flags | Implemented | Implemented | order tests |
| Customers, messages, abandoned carts, reviews | Implemented | Implemented | order tests |
| Exports | CSV and Excel | CSV, Excel and PDF | API and file tests |
| Staff access, performance, activity | Implemented | Implemented, with usernames and passwords | API and file tests |
| Two-factor sign-in | Implemented | Implemented. **Users must enrol again** | API and file tests |
| Mobile app, push, offline notice | Implemented | Implemented. **Devices must enable push again** | tests use a fake push service |
| Restore points inside the database | Implemented | **Replaced** by `backup_databases` and `restore_database`. There is no restore button | backup test |
| Storefront API | Implemented | Implemented | API tests |
| Versioned API and OpenAPI | Missing | Implemented | API tests |
| Website content management | Missing | Design only: [cms.md](cms.md) | |

## Intended differences

1. Staff use a username and password. An imported staff member signs in with the old key once and must then choose a password.
2. `/api/store` serves storefronts only. Dashboard actions no longer pass through it.
3. The restore button was removed because it overwrote live records for every user.
4. Orders by phone, chat or in person, and free orders for promotion or photo shoots, are new.
