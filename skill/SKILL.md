---
name: kunaki-order
description: Place a physical CD/vinyl/cassette order via Kunaki. Use when Cam wants to order physical copies of a release — for merch tables, fan orders, or restocking. Handles shipping quotes, order placement, and tracking.
---

# Kunaki Order Skill

Use this skill to order physical copies of a release via Kunaki's manufacturing service.

## When to use

- "Order X copies of YHTBT on vinyl for the show"
- "Ship 5 CDs to [address]"
- "How much would it cost to ship [release] to [location]?"
- "Check the status of Kunaki order [ID]"
- "What does the [album] CD look like on Kunaki?"

## What you need

Before placing an order:
1. **Product ID** — the 10-character Kunaki ID for the product (e.g., `PX00LRNY2H`). Check `~/the-lab-vault/kunaki-products.json`. If not there, the product needs to be created at kunaki.com first.
2. **Recipient address** — name, address, city, state, zip, country
3. **Quantity** — how many units

## Workflow

### Step 1 — Confirm the product ID

Check `~/the-lab-vault/kunaki-products.json` for the product ID. If it's not registered:
- Tell the user the product needs to be published on Kunaki first
- Direct them to kunaki.com to upload artwork + audio
- Once they have the Product ID, add it to the JSON file

### Step 2 — Get shipping options

Call `kunaki_get_shipping_options` with the destination address and product(s).

Present options clearly:
- "USPS First Class Mail — 2-5 days — $1.29"
- "UPS Ground — 2-4 days — $7.90"
- "FedEx 3-day — $8.24"

Ask the user which shipping option they want, OR auto-select the cheapest for non-urgent orders.

### Step 3 — Confirm before ordering

Show a summary:
```
Ready to order:
- 2× YHTBT CD (Jewel Case) [PX00XXXXXXXX]
- Ship to: John Smith, 215 Maple St, New York NY 10004
- Via: USPS First Class Mail ($1.29)
- Estimated: 2-5 days
- Total (approx): $5.29 (2 units × $1.00 + $1.29 shipping)

Place order?
```

Wait for confirmation before calling `kunaki_place_order`.

### Step 4 — Place the order

Call `kunaki_place_order` with the confirmed details. Save the returned `order_id`.

### Step 5 — Confirm and save

Report the order ID and note that Kunaki ships in ~24 hours. Offer to check status later.

If the user wants tracking, call `kunaki_get_order_status` with the order ID.

## Getting product images

If someone asks what a product looks like, call `kunaki_get_product_images` to get all image URLs, then display or share the front cover URL.

## Getting buy links

If someone asks for a link to buy physical copies, call `kunaki_get_buy_link` to get the Kunaki-hosted PayPal sales page URL.

## Product registry format

```json
{
  "YHTBT": {
    "cd_jewel": "PX00XXXXXXXX",
    "cd_jacket": null,
    "vinyl_12": "PX00YYYYYYYY",
    "vinyl_7": null,
    "cassette": "PX00ZZZZZZZZ"
  },
  "Coasts": {
    "cd_jewel": null,
    "vinyl_12": null
  }
}
```

## Notes

- Pricing: CD jewel $2.00/unit, CD jacket $1.50, CD disc-only $0.75, vinyl 12" $36, 7" $15, cassette $5. Plus shipping.
- Free UPS Ground for US orders over $400 to a single address
- Manufacturing takes ~24 hours; USPS shipments aren't trackable
- Test mode: add `test_mode: true` to validate without placing a real order
- Credentials come from env vars — never ask Cam for his password
