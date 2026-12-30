# Existing system audit

Source: `business-oms` at commit `6a8c7a2` (Next.js, TypeScript, PostgreSQL or SQLite). The repository was read and run locally. Its five test suites passed before this work started. Nothing in it was changed.

The GoGully storefront repository was not available. Its needs were taken from the two API routes it calls, from the legacy documentation, and from the answers of the running legacy app.

## Structure

| Area | Location | Notes |
| --- | --- | --- |
| Owner and staff dashboards | `src/app/admin`, `src/app/staff` | One client component tree. Tabs are selected by `?tab=` |
| Storefront API | `src/app/api/channel`, `src/app/api/store` | Bearer key for each brand |
| Documents and reports | `src/app/api/documents`, `src/app/api/export` | PDF, CSV and Excel |
| Photo upload and delivery | `src/app/api/upload`, `src/app/media/[id]` | Images are stored in the database |
| Daily job | `src/app/api/demo-close` | Vercel cron at 00:10 IST, protected by `CRON_SECRET` |
| Business rules | `src/server/*.ts` | Orders, fulfilment, couriers, finance, push, recovery |
| Schema | `database/001.sql` to `007.sql` | 25 tables in the schema `gogully_demo` (demo) or `gogully` |

## Data

- Each brand has its own database: GoGully uses the primary URL, and the others use `oms_<brand>_demo` on the same server and account.
- Orders, products and drafts are JSON documents. `console_data` is a key-value table for settings, bins, scans, messages and daily reports.
- Money is stored in whole rupees.
- Only the GoGully database stores the owner's second factor.

## Access

- One owner key (`STORE_ADMIN_KEY`) opens all brands. The key also protects the authenticator secrets.
- Staff sign in with a generated key. The roles are Operations, Fulfilment and Returns.
- Sessions are signed cookies.

## Business rules that were carried over

- COD takes an advance of ₹100, or the whole total when it is ₹100 or less.
- A coupon discount is rounded down to a whole rupee.
- Checkout reserves stock. Reservations use the Receiving bin first, then named bins by name.
- A repeated checkout request ID returns the first order. Changed details with the same ID are refused.
- The chargeable weight is the larger of actual weight and L × W × H ÷ 5, in 500 g slabs.
- "Balanced" courier choice scores the fee plus ₹12 for each transit day.
- An open delivery failure blocks delivery until a retry is requested.
- An amount mismatch in a courier transfer stops automatic matching for that AWB.
- Only the online payment is refundable on a failed delivery.

## Environment variable names

`ALLOW_SQLITE`, `CRON_SECRET`, `DATABASE_DIRECT_URL`, `DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `ENABLE_LIVE_PAYMENTS`, `GOGULLY_DEMO`, `OMS_CHANNEL_KEY`, `OMS_FASHION_CHANNEL_KEY`, `OMS_COOKIES_CHANNEL_KEY`, `OMS_SEED`, `PG_POOL_MAX`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, `SITE_URL`, `STOREFRONT_URL`, `STORE_ADMIN_KEY`, `STORE_BACKUP_DIR`, `STORE_DIR`, `VERCEL_ENV`.

## Weak points addressed by the new system

| Weak point | Change |
| --- | --- |
| The order state is one value plus flags | Four separate states with a transition table and a history |
| All brands share one database account | One URL, and so one account, for each database |
| Anyone with the owner key is the owner | Named accounts, passwords and two-factor sign-in |
| The owner key also encrypts second factors | A separate `FIELD_KEY` |
| Images live in the business database | File or S3 storage. The public URLs stay the same |
| Restore replaces business tables in place | Restore goes to a new database. Live data is never overwritten |
