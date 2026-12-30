# Architecture

One Django application with one module for each business area. It has no internal services to deploy or version separately.

```mermaid
flowchart TB
  G[GoGully website<br>Next.js] -->|Bearer key| API
  U[Owner and staff browsers] -->|Session and 2FA| D
  subgraph OMS[Django OMS]
    API[Storefront API] --> S
    D[Dashboard<br>React app, JSON API] --> S
    W[Celery worker and scheduler] --> S
    S[Services<br>roles, rules, transactions] --> R{Brand router}
    S --> P[Provider adapters]
  end
  R --> C0[(Control)]
  R --> B1[(GoGully)]
  W --- Q[(Redis)]
  S --> M[S3 or disk<br>product photos]
  P --> Y[Razorpay]
  P --> Y[NimbusPost]
  P -.not connected yet.-> Z[SMS]
```

## Layers

| Layer | Where | Rule |
| --- | --- | --- |
| Entry | `dashboard/api.py`, `dashboard/views.py`, `storefront_api/views.py` | Read the request, call a service, format the answer |
| Actions | `dashboard/actions.py` | One entry for each button: form, roles and service |
| Pages | `dashboard/pages.py` | One function for each page, with its roles |
| Services | `apps/*/services.py` | All writes. Check the role, lock rows, change state |
| Reports | `apps/analytics/dashboard.py`, `services.py` | Read only |
| Providers | `apps/integrations` | The only place that may talk to outside companies |

## Order flow

```mermaid
sequenceDiagram
  participant S as Storefront
  participant A as API
  participant DB as Brand database
  S->>A: quote
  A-->>S: total, due now
  S->>A: purchase (request ID, expected total)
  A->>DB: lock stock rows in ID order
  A->>DB: order, lines, stock movements
  A-->>S: order ID, payment ID
  S->>A: verify (signed answer of the payment window)
  A->>DB: payment entry, order to verification
  Note over A,DB: The same request ID returns the same order
```

```mermaid
stateDiagram-v2
  [*] --> unpaid
  unpaid --> verify: payment verified
  unpaid --> expired: 30 minutes
  verify --> packing: staff confirm
  packing --> booked: courier and AWB
  booked --> shipped: handed over
  shipped --> out
  out --> shipped: retry
  shipped --> delivered
  out --> delivered
  shipped --> rto
  out --> rto
  unpaid --> cancelled
  verify --> cancelled
  packing --> cancelled
```

Payment, returns and settlement have their own states. The full table is `TRANSITIONS` in `apps/orders/workflow.py`. An order is complete when it is delivered, its COD is settled and no return is open.

## Money flow

```mermaid
flowchart LR
  Checkout -->|capture| L[(Payment ledger)]
  Courier[Courier statement] -->|exact match| L
  Courier -->|wrong amount| E[Exception for review]
  Return -->|refund| L
  L --> Cash[Cash collected]
  Delivered[Delivered orders] --> Profit[Profit and loss]
```

## Decisions

1. **A missing brand is an error.** The router never picks a default. A brand cannot change inside a transaction.
2. **No transaction spans two databases.** A brand action commits in one brand database. Sign-in and staff records commit in the control database.
3. **Important writes do not need Redis.** Orders, stock and payments commit in the request. Celery sends notices and runs scheduled jobs. If Redis is down, `/api/cron/daily` can run the daily work.
4. **Money is an integer number of paise.** Splits use the largest-remainder method, so parts always add up.
5. **React and Vite for the dashboard, and no second copy of the rules.** The owner asked for a React dashboard with the design of the Brandstrek XHR app. The browser gets page data, form fields and allowed actions as JSON from `/api/dashboard/`. Django still checks every role, entry and state change.
6. **No Channels.** Pages refresh after each action and push covers alerts. Add it only if live screens become necessary.
7. **No Django admin.** It would bypass the services, their locks and their history.
8. **GoGully first, and one codebase.** GoGully is the only brand in the settings. The brand router stays, so a later brand is a new database and a few settings, not a copy of the code. The tests use two extra brands to prove that data stays separate.
9. **No simulated providers.** A connection that does not exist returns `None`, and the application says so and offers the manual way. Stand-ins exist only in `tests/`. A real payment can therefore never be confused with a test.
