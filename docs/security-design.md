# Security design

| Risk | Control |
| --- | --- |
| Seeing another brand's data | Separate databases, a router that refuses to guess, and membership checked on every request |
| Staff seeing owner figures | Roles checked in the page table, in the action table and again in each service |
| Password guessing | Argon2, 12 characters or more, 10 attempts per account and 40 per address in 5 minutes |
| Stolen owner password | Authenticator code, required in production. Codes work once. Eight recovery codes, stored as hashes |
| Stolen session | 8 hours, HTTP-only, secure cookies. A password, factor or role change ends sessions |
| Script injection | React escapes text, and a policy that allows only the site's own files |
| Forged requests | CSRF tokens. Redirects stay on the site |
| Double submission | One-time form keys, unique request IDs and row locks |
| Fake webhooks | HMAC check in constant time and unique event IDs |
| Harmful uploads | Type and size checks. Images are decoded and written again as WebP |
| Spreadsheet formulas in exports | Text starting with a formula sign is quoted |
| Push used to reach internal servers | Only known push services are accepted |
| Leaked database copy | Authenticator and push secrets are encrypted with `FIELD_KEY`, which is not in the database |

## Keys

`SECRET_KEY`, `FIELD_KEY`, `CRON_SECRET` and one channel key for each brand. Production refuses short values for the first two. Channel keys must be different and have at least 32 characters.

- Changing `SECRET_KEY` signs everyone out.
- Changing `FIELD_KEY` makes stored authenticator secrets unreadable. Remove the factors first.
- To change a channel key, change it in the storefront at the same time.

## Database accounts

Give each brand database its own account, with rights to that database only. `create_databases` needs an account that may create databases. Do not use that account to run the application.

## Outside services

The application calls Razorpay only when keys are set, and refuses live keys unless `RAZORPAY_LIVE=yes`. A payment counts only after a signature check and an answer from Razorpay itself. The secret key never leaves the server. NimbusPost gets the delivery address only for a booking, and only with `NIMBUS_LIVE=yes`. No code calls an SMS service yet. Web Push is optional, and its messages carry no customer or order details.

## Not done

- No outside penetration test.
- Customer names, phones and addresses are stored as plain text in each brand database. Use disk encryption from the hosting provider.
- There is no automatic deletion of old customer data. Decide a retention period before real use.

## Dashboard API

- `/api/dashboard/` uses the session cookie and a CSRF token. It has no key for other sites.
- `encode.py` lists every field that may leave the server. A record without a list raises an error.
- Courier fees, unit costs and other order costs are added only for the owner. Tests check every page for each role.
- The page at `/app/` holds no private data. All answers carry `Cache-Control: private, no-store`.

## Private order links

The secret of a link is derived with the server key and is never stored. The database holds only its digest. The secret is behind the `#` in the address, so it does not reach the website's server logs. A link works for one order, 48 hours and the invited mobile number. The owner can withdraw it.
