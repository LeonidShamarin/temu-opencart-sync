**English** | [Українська](README.uk.md)

# Temu → OpenCart → SAP: sales accounting and stock sync

**Live demo:** https://temu-opencart-sync.vercel.app (one simulated week, no keys, no AI)

An integration for a shop whose main ledger is SAP Business One, with OpenCart sitting between
SAP and the marketplace. Temu sales reach the ledger as summary orders, and the stock shown on
Temu never lets the shop sell more than it has. Tested on a mock of the Temu Open API and a
simulation of OpenCart + SAP: 32 tests and a simulation of 5 × 30 days of the shop's work.

## The problem

- SAP overwrites OpenCart stock about every 15 minutes; website orders go to SAP as drafts and
  reserve the goods. So simply lowering OpenCart stock on a Temu sale does not work: the next
  export brings the old number back.
- Sending every retail Temu purchase as a separate order would overload SAP. What is needed is
  one **summary order** from a technical customer 2-3 times a day: sales of 2 + 2 + 1 of one
  SKU become one line of 5.
- No double accounting after a crash or restart; cancellations before and after the summary;
  returns do not increase stock automatically; a journal shows what was sent and what waits.

## How it works (`sync.py`)

A pass every 15 minutes, and the order matters:

1. **Temu stock** in one request (`temu.local.goods.sku.stock.query`).
2. **Orders** (`bg.order.list.v2.get`) by update time with a 10-minute window overlap, all pages,
   capped at 50 pages (if there are more, the cursor stops at the last item read, not at "now").
   Every Temu line (`orderSn`) goes into a SQLite journal with a state.
3. **Summary** (every 8 hours): all lines not yet accounted for → one OpenCart order. The SKU
   comes from `extCode`, bundles are multiplied by `soldFactor`. The summary record with its key
   is written to the journal first, then the order with the key in its comment: after a crash
   the pass finds the order by the key instead of creating a second one.
4. **Stock on Temu** = OpenCart stock − Temu sales SAP has not reserved yet − safety stock. What
   is sent is the **difference** from what step 1 read, with a unique `requestUniqueKey`; the
   intent is written to the journal before the request, so after a crash the same request is
   repeated with the same key and Temu does not apply it twice.

Line states: `waiting` (Pending: the quantity can still change, it does not go into a summary,
but stock already holds it), `pending`, `summarized`, `canceled` (before the summary), `review`
(cancelled or reduced after the summary: the SAP reservation stays until a manager decides),
`unmapped` (`extCode` not found in OpenCart).

If one SKU is sold through several Temu SKUs (single and bundle), free stock is split between
them in proportion to the last 7 days of sales, and in total never more than exists is shown.

## Measured

Simulation (`simulate.py`): 12 SKUs, one of them also as a bundle of 2; Temu buyers, wholesale
orders on the website, SAP exchange every 15 minutes, shipments, deliveries, cancellations before
and after accounting, quantity changes in Pending, process crashes in the middle of a summary
(5% of summaries), rate limits (3% of passes), sales between reading orders and writing stock.
5 runs × 30 days:

| Variant | Sold on Temu | Sold beyond stock | Accounting mismatches | Summaries | Crashes recovered |
|---|---|---|---|---|---|
| naive: Temu stock = OpenCart stock | 14 250 | **3 125** (22%) | 0 | 450 | 28 |
| this integration | 13 181 | **14** (0.1%) | 0 | 450 | 21 |
| this integration + safety stock of 1 | 12 550 | 11 | 0 | 450 | 18 |

"Accounting mismatches" = every valid unit sold on Temu appears in OpenCart exactly once
(`review` lines counted separately). Share of time Temu shows less than it could: 1.4%.

The remaining 0.1% of oversell comes from time windows between passes, not from the logic:
- Temu itself puts goods from a cancelled order back on sale while SAP still holds them
  reserved; until the next pass they can be sold a second time;
- the website and Temu sell the same last unit within one 15-minute cycle.

Both shrink with a more frequent stock pass or a safety stock.

## What broke along the way (and was fixed)

- **An idempotency key built from the request content.** A key made of SKU, target and sales
  repeated hours later with the same numbers; Temu rejected the request as a repeat while the
  journal recorded the change as accepted. 179 extra units in one run. The key is now unique per
  change and stable only across retries of the same intent.
- **The difference from its own expectation.** The first version computed the expected Temu
  stock from the journal; any divergence lived forever (1 450 extra units over 5 runs). The
  difference is now taken from the actual stock read from Temu.
- **Order of steps.** Stock was read after orders: a sale between them was "poured back"
  (80 → 33 units after the fix).
- **Shared stock of a bundle.** The single SKU and the bundle each showed the whole stock
  (19 of the 33 extra units); stock is now split.
- **One wrong `extCode` stopped stock updates for all products.** Found by a test.
- **The live gateway ≠ the documentation:** an unknown `app_key` returns `4000000`, not
  `3000026`; the client does not retry such a request (see below).

## Checking the Temu API

**Signature** (`temu_client.sign`) gives `4CCF219942D4180C6DDA3CE36C1B838F` on the documentation
example: MD5(app_secret + keys sorted by ASCII as `keyvalue` + app_secret), upper case.

**Live EU gateway** `https://openapi-b-eu.temu.com/openapi/router`, 6 requests with made-up keys
(05.10.2026):

| Request | Per documentation | Gateway answered |
|---|---|---|
| empty body | 3000002 no type | 3000002 |
| only `type` | 3000010 no timestamp | **3000025 no app_key** |
| non-existent method | 3000003 | 3000003 |
| old timestamp | 3000012 expired | **4000000** (checks the key first) |
| made-up app_key | 3000026 | **4000000 "The application information query is abnormal"** |
| no `sign` | 3000040 | 3000040 |

The answer is always HTTP 200 with `success`, `errorCode`, `errorMsg`, `requestId`, ~50 ms.

**The mock** (`temu_mock.py`) reproduces this and the fields from the method reference:
`parentOrderMap` + `orderList`, `productList[].extCode/soldFactor`,
`canceledQuantityBeforeShipment`, the `updateAtStart/updateAtEnd` filter, pages up to 100;
`bg.local.goods.stock.edit` with a full or a differential update (not both, 150013003), no
duplicate SKUs (150013001), 0..1 000 000 (150013002), `requestUniqueKey`.

Documentation source: a copy of the partner.temu.com portal at
github.com/opastorello/temu-api-docs (unofficial); the signature and error codes were checked
against the live gateway.

## Not verified (needs seller keys)

- numeric order status codes (the documentation only names them: Pending, Unshipped, Shipped,
  Delivered, Canceled; the mock uses 1-5);
- real field values in an EU seller's orders;
- how long app approval takes for a seller from Spain;
- the real OpenCart ↔ SAP exchange of a specific shop (simulated here from a description).

## Run

```bash
pip install -r requirements.txt pytest
python -m pytest -q          # 32 tests, no network
python simulate.py           # the table above, ~5 min
```
