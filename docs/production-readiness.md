# Production readiness checklist

**Status: not ready for real sales.** It is ready for review and for a staging rehearsal. Razorpay needs keys and a test with its test mode. Courier booking and SMS are not connected.

## Verified

- [x] Tests, type checks, lint and migration check pass
- [x] GoGully website test against this OMS, on one computer, with a stand-in for Razorpay
- [x] Import from legacy SQLite and PostgreSQL databases with sample data
- [x] Backup and restore of one brand
- [x] All pages at desktop, tablet and phone width in Chrome
- [x] `check --deploy` with production settings

## Before staging

- [ ] Build the Docker image and start Compose. This was not possible on the development computer
- [ ] Run Celery with a real Redis
- [ ] Test S3 storage with a real bucket
- [ ] Test installation, camera and push on an Android phone and an iPhone

## Before real use

- [ ] Rehearse the import with a copy of the real data and have the owner check the figures
- [ ] Decide on hosting, backups, log alerts and an error tracker
- [ ] Test Razorpay with test keys, set up its webhook, then switch to live keys
- [ ] Add the NimbusPost keys, check the prices, then book and cancel one real parcel
- [ ] Connect and test SMS
- [ ] Enter opening stock, unit costs, owner money and past expenses
- [ ] Decide whether private order links (`pilotShop`) are still needed, and build them if so
- [ ] Have an accountant confirm the GST rate, the GSTIN and the invoice format
- [ ] Decide how long to keep customer data
- [ ] Arrange a security review
- [ ] Get the owner's approval to switch the storefront
