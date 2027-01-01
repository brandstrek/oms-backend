# Database design

The control database holds people and brands. Each brand database holds one business. No foreign key crosses databases: brand tables store the actor's ID and name as text.

## Control database

```mermaid
erDiagram
  User ||--o| SecondFactor : has
  User ||--o{ Membership : has
  Brand ||--o{ Membership : has
  User ||--o{ SavedView : has
  User ||--o{ SecurityEvent : has
  Membership { string role "Owner, Operations, Fulfilment, Returns" }
```

`RateBucket` counts sign-in attempts and API writes. Django's session table is also here.

## Brand database

```mermaid
erDiagram
  Product ||--|| StockItem : has
  StockItem ||--o{ BinBalance : "stored in"
  Location ||--o{ BinBalance : holds
  Product ||--o{ Movement : has
  Product ||--o{ CostHistory : has
  Product ||--o{ Review : has
  Supplier ||--o{ PurchaseOrder : receives
  PurchaseOrder ||--|{ PurchaseLine : contains
  Product ||--o{ PurchaseLine : "ordered in"
  PurchaseOrder ||--o{ SupplierPayment : has
  Customer ||--o{ Order : places
  Order ||--|{ OrderLine : contains
  Product ||--o{ OrderLine : "sold in"
  Order ||--o{ OrderEvent : has
  Order ||--o| Invitation : "placed from"
  Order ||--o{ PaymentEntry : has
  Order ||--o| PackSession : has
  Order ||--o| Shipment : has
  Order ||--o{ TrackingEvent : has
  Order ||--o{ DeliveryAttempt : has
  Order ||--o| ReturnCase : has
  Order ||--o| Order : replaces
  Order ||--o{ CheckoutDraft : "comes from"
```

Other tables: coupons, media, webhook events, courier rules, remittances, expenses, owner money, daily reports, finance rules, messages, push devices, work events, activity and idempotency keys.

## Rules kept by the database

- An order's paid amount is between 0 and its total.
- Quantities are at least 1. Prices are not negative.
- Stock cannot be negative. No business rule permits it.
- One line for each product in a purchase order, one balance for each product and bin.
- Request IDs, invoice numbers, transfer IDs and webhook event IDs are unique.

## History

Stock movements, order events, payment entries, supplier payments and cost history are only added to. A correction is a new, opposite entry. Expenses are voided, not deleted.

## Adding a brand

1. Add the slug to `BRANDS`.
2. Set `BRAND_<SLUG>_DATABASE_URL` and `OMS_<SLUG>_CHANNEL_KEY`.
3. Run `python manage.py create_databases` if the database does not exist.
4. Run `python manage.py migrate_all`.
5. Run `python manage.py create_owner <username>` to register the brand for the owner.
6. Optional: add its products in `apps/catalog/seed/<slug>/`, as `products.json` and `details.json`, then run `python manage.py load_catalogue --brand <slug>`.
