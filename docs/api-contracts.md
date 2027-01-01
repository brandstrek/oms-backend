# API contracts

Every storefront request needs `Authorization: Bearer <channel key>`. The key selects the brand on the server. A request cannot name a brand. Keys belong on the storefront's server, never in browser code.

## Compatible endpoints

These keep the formats, status codes and error texts of the Next.js system, except for payment.

`GET /api/channel?op=<operation>&id=<id>`

| op | Returns |
| --- | --- |
| `catalogue` | Active products with price and stock |
| `reviews` | Approved reviews of the product `id` |
| `order` | Receipt and tracking of the order `id` |
| `invoice` | Invoice PDF of the order `id` |
| `media` | Product photo `id` |
| `status` | `{"payments": "off"}`, `"test"` or `"live"` |

`POST /api/store` with JSON

| action | Purpose |
| --- | --- |
| `quote` | Price a bag. Fields: `items`, `coupon`, `partial` |
| `purchase` | Place an order. Adds `request`, `expected`, `address`, optional `draft`. Refused while `payments` is `off` |
| `verify` | Confirm the payment with the signed answer of the payment window |
| `draft` | Save an unfinished checkout |
| `review` | Submit a review for a delivered order |
| `pilotShop` | Private order link. `op` is `view` or `place`, `invite` is the 48-character secret. `place` adds `address`, `price` and `confirm: true`. The answer has `offer`, `ref`, `placed` and, after the order, `id` |

Amounts are whole rupees. `request` is a UUID. The same `request` with the same details returns the first order. If `expected` differs from the current total, the order is refused.

## Payment

1. `purchase` reserves the stock for 30 minutes and returns `id`, `provider`, `key` and `amount` in paise. If nothing is left to pay, it returns `id` and `paid: true`. If the order was not paid in time, it returns `expired: true`; send the order again with a new `request`.
2. The website opens the Razorpay window with `provider` and `key`.
3. `verify` sends the signed answer. The OMS checks the signature, makes sure that Razorpay holds the money, and moves the order to verification.
   The webhook `POST /api/webhooks/razorpay/<brand>` does the same when the shopper closed the page.
4. An unpaid order expires after 30 minutes and its stock is released.

## Versioned API

`/api/v1/products`, `/api/v1/quotes`, `/api/v1/orders` and `/api/v1/orders/<id>`. The full description is [openapi.yaml](openapi.yaml), also served at `/api/v1/schema`. Regenerate it with:

```
python manage.py spectacular --validate --fail-on-warn --file docs/openapi.yaml
```

## Other endpoints

- `GET /healthz/` reports each database.
- `GET /api/cron/daily` runs the daily jobs. It needs `Authorization: Bearer <CRON_SECRET>`. Repeating it is safe.
