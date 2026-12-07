# python-searcher

Daily price tracker that monitors products on Serbian, Amazon, and Austrian sites and sends a **Telegram notification** whenever a price drops.

Runs entirely on **GitHub Actions** — no server, no domain, no cost.

## How it works

1. You add product URLs to `products.yaml` (edit directly in GitHub browser)
2. A GitHub Actions workflow runs every day at 8am UTC
3. Each URL is scraped for its current price
4. If the price dropped since the last check, a Telegram message is sent
5. Updated prices are committed back to the repo automatically
6. Amazon is searched for discounted shoes of the brands you list (see [Deals](#4-deals))

## Supported sites

| Region  | Sites                                          |
| ------- | ---------------------------------------------- |
| Serbia  | Gigatron, Tehnomanija, Shoppster, Fashion&Friends |
| Austria | MediaMarkt.at, Geizhals.at                     |
| Amazon  | amazon.com, amazon.de, amazon.co.uk, amazon.at |

Amazon pages are priced with the delivery location set to Austria (override with
`AMAZON_SHIP_TO=<country code>`). A listing Amazon will not deliver there is
reported as out of stock, so only add ASINs that ship to Austria — usually a
specific size/colour child ASIN rather than the parent listing.

## Setup

### 1. Add GitHub Secrets

Go to **Settings → Secrets and variables → Actions** and add:

| Secret      | Value                                                                 |
| ----------- | --------------------------------------------------------------------- |
| `BOT_TOKEN` | Your Telegram bot token (from [@BotFather](https://t.me/BotFather))   |
| `CHAT_ID`   | Your Telegram chat ID (from [@userinfobot](https://t.me/userinfobot)) |

### 2. Add products to track

Edit `products.yaml` in the GitHub browser:

```yaml
products:
  - url: https://www.gigatron.rs/some-product
    name: Sony WH-1000XM5
  - url: https://www.amazon.de/dp/XXXXXXX
    name: Kindle Paperwhite
```

### 3. Sizes

Shoes are tracked only in the wearer's sizes, set in the `sizes` block of
`products.yaml` (cm, US and per-brand EU labels). A store offering every size
but those counts as out of stock, so no price drop there is reported, and the
wanted size reappearing is what triggers "back in stock". Store pages are read
for their size lists (Sportvision, Run'n'more, Intersport); an Amazon shoe url
must itself be the child ASIN of a wanted size — the checker names the right
ASINs when it is not. When Amazon drops that child from the listing and offers
no wanted size at all, the entry is kept as out of stock and reported once.
Products without a `gender` (a watch) are not filtered.

Clothing works the same way with the letter sizes under `clothing` (M, L) and
jeans with the exact waist/length pair under `jeans`, per model (`"Levi's 512":
['32/34']`, matched on the start of the product name): a Fashion&Friends page
is read for the sizes still in stock, and a jacket left only in other sizes
counts as out of stock.

### 4. Deals

Besides the listings you name, `deals.py` looks for shoes you did not: for each
brand under `deals` in `products.yaml` it reads Amazon.de's shoe search and
reports every model selling at least `min_discount` percent (40) below its
standard price, in whatever sizes and colours it comes.

```yaml
deals:
  min_discount: 40
  max_pages: 4      # search pages read per brand, 48 results each
  brands:
    - Camper
    - Steve Madden
```

A model's standard price is the highest it has been seen at: the list price
Amazon quotes beside the current one (UVP), a dearer colour or size of the same
model in the results, or any earlier run — remembered in `data/deals.json`. A
model with no list price is therefore only recognised as discounted once it has
been seen at its full price.

A deal is reported once. It is reported again when it gets at least 10% cheaper
still, or when it ended and came back. The search prices a model by one variant
and does not say which sizes share that price — the link opens that variant.

Each brand costs up to `max_pages` requests a run. Amazon blocks a runner that
asks too much, so the scan runs after the price check, stops at the first sign
of a block, and says so in Telegram. Spell a brand the way Amazon's brand
filter does; one that matches nothing is reported.

### 5. Run manually to test

Go to **Actions → Check Prices → Run workflow**.

## Project structure

```
├── .github/workflows/check_prices.yml   # daily schedule + manual trigger
├── scrapers/
│   ├── base.py        # abstract scraper interface
│   ├── serbian.py     # .rs sites
│   ├── austrian.py    # .at sites
│   ├── amazon.py      # amazon.*
│   ├── trebapatike.py # trebapatike.rs price aggregator (all Serbian shoe stores)
│   └── sizes.py       # wanted sizes + per-store size lists
├── data/
│   ├── last_prices.json   # auto-managed, committed by workflow
│   └── deals.json         # standard price per model, auto-managed
├── products.yaml          # edit this to add/remove tracked products
├── checker.py             # main script invoked by workflow
├── deals.py               # brand-wide deal finder, run after the checker
└── requirements.txt
```
