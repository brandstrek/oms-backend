# Migration plan

The Next.js system stays in service until every step here has passed. Nothing in this plan has been run on production data.

## Rehearse each brand on a copy

1. Make a copy of the legacy database with the provider's backup or branch feature. Never point the import at production.
2. Create an empty target: `create_databases`, then `migrate_all`.
3. Try it: `python manage.py import_legacy gogully <copy URL> --dry-run`. This checks everything and then rolls back.
4. Import it: run the same command without `--dry-run`.
5. Compare the report with the legacy dashboard: orders, totals, stock, pending COD and profit.

The default source schema is `gogully`, which holds real data. The import refuses demo and test orders. The target must be empty. The source is only read.

## What moves

Products, photos, stock, bins, costs, suppliers, purchases, customers, orders, payments, shipments, returns, transfers, expenses, messages, drafts, daily reports, staff and activity. Order IDs, request IDs, AWBs, invoice numbers, SKUs and photo addresses stay the same.

## What does not move

| Item | Action |
| --- | --- |
| Owner key | Create the owner with `create_owner` |
| Two-factor enrolment | Enrol again |
| Push subscriptions | Enable again on each device |
| Restore points | Keep the legacy database as an archive |

Staff keys do move, as strong hashes. Each person signs in with the old key once and must then choose a password.

## Switch the storefront

This needs the owner's approval.

1. Run the GoGully repository's own two-server test against a Django staging address.
2. Choose a quiet time. Stop order entry on the old system.
3. Take a final copy, import it and compare the report.
4. Set the storefront's OMS address to Django. Keep the same `OMS_CHANNEL_KEY`.
5. Place one small real order, follow it to delivery and refund it.

## Go back

Point the storefront's OMS address to the Next.js system. Orders taken by Django after the switch are not in the old database. Export them with the sales report and enter them again. Keep the first period short and watched for this reason.
