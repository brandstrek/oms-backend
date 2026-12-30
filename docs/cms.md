# Website content: extension point

Not built. This page records where it belongs, so that it stays separate from order handling.

- **Module:** `apps/content`, added to `BRAND_APPS`. Each brand's content then lives in its own database.
- **Entry:** one row for each place on the site, such as `home.banner`, with its type.
- **Version:** entry, number, JSON body, author and time. Versions are never changed.
- **Published version:** a pointer on the entry. Publishing moves the pointer. Undo moves it back.
- **Media:** reuse `MediaAsset` and the existing upload checks.
- **API:** `GET /api/v1/content/<key>`, with the same brand key. It returns the published version only.
- **Access:** a new "Content" role with no order or customer rights.

The module may read products to link them. Orders, stock and payments must not import it. The storefront needs a small change to read the content, and must keep its current content when the API does not answer.
