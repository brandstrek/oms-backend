# How each figure is calculated

Dates are Indian calendar days. Order figures use the date the order was placed. The code is in `apps/analytics/dashboard.py` for the overview and `apps/analytics/services.py` for the other reports.

## Money now

These figures ignore the selected period.

| Figure | Calculation |
| --- | --- |
| Closing balance | Owner money + cash collected − expenses − payments to suppliers |
| Cash collected | Online payments − reversals + settled COD − refunds |
| Manufacturer balance due | For each purchase order: goods received at cost − paid. Overpayment is shown as an advance |
| Pending COD | Unpaid balance of delivered orders whose settlement is pending or has a wrong amount |
| Refunds due | Return cases waiting for a refund |
| Stock value | Available units × unit cost. Products without a cost are counted separately |

## Sales in the period

| Figure | Calculation |
| --- | --- |
| Confirmed sales | Totals of delivered orders that the customer kept |
| Confirmed sales profit | Confirmed sales − product cost − courier and other order costs, for sale orders |
| Orders placed (value) | Totals of verified to delivered orders. Includes COD not yet collected and orders returned later. Excludes unpaid, expired, cancelled, RTO, free and replacement orders |
| Average order | Value of orders placed ÷ their number |
| Product cost | Unit cost at the time of sale × quantity. Goods that came back and were restocked cost nothing. Damaged and free goods keep their cost |
| Net profit | Confirmed sales − product cost − order costs − operating expenses. Before tax |
| Operating expenses | Expenses by expense date, without voided ones, deposits and courier wallet top-ups |
| Delivery success | Delivered ÷ (delivered + RTO) |
| NDR rate | Dispatched orders with a failed attempt ÷ dispatched orders |
| RTO rate | RTO orders ÷ dispatched orders, including those in transit |
| Return rate | Delivered orders with a return case ÷ delivered orders. Exchanges are not included |

## Charts

| Chart | Calculation |
| --- | --- |
| Stock in, out and balance | In: opening stock, purchases and corrections. Left: available now. Out: in − left. Units reserved for open orders count as out |
| Order status | Each paid or free order once. Cancelled and expired orders are left out |
| Order pipeline | Paid and free orders of the period by their present step. An order sent back or lost is in no step |
| Payment type | Value of sale orders in the period, prepaid and COD |
| Delivery results | The delivery, NDR, RTO and return rates above. A dash means that there is nothing to measure |
| From sales to profit | Confirmed sales, less product cost, order costs and expenses, gives net profit |
| Best products | Order value in the period |
| Batches payable | Goods received, paid and due for the last eight purchase orders |
| Expenses against sales | All money paid out, with supplier payments and deposits, beside confirmed sales. Last 12 months, and every year |
| Expenses by category | Money paid out in the period, with supplier payments as "Stock payments". The five largest categories of all time have their own colour. The rest are "All other" |

## Other reports

| Figure | Calculation |
| --- | --- |
| Reorder quantity | Daily demand × (lead days + buffer days) − stock − incoming, rounded up, at least 0 |

## Read these with care

- **Sales are not cash.** A COD order is a confirmed sale at delivery. The cash arrives with the courier transfer.
- **Closing balance needs every entry.** It is right only when all owner money, expenses and supplier payments are recorded. Compare it with the bank.
- **Missing unit costs overstate profit.** The overview shows how many lines lack a cost.
- **Paying a supplier is money out but not a cost.** The goods become a cost when they are sold or given away.
- **GST figures use the rate the owner enters.** An accountant must check them before filing.
