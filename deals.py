"""Finds shoes of the brands in products.yaml selling far below their standard price.

Unlike checker.py, which watches the listings it is given, this reads Amazon's
search results for whole brands and reports the models it finds discounted —
each one once, when it first qualifies.
"""

import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlencode

from checker import load_config, send_telegram
from scrapers.amazon import AmazonScraper
from scrapers.base import ScrapingError

DEALS_FILE = Path("data/deals.json")

# The one storefront searched. Its prices are remembered from run to run, so
# they have to stay in one currency.
STORE = "https://www.amazon.de"
CURRENCY = "EUR"

DEFAULT_MIN_DISCOUNT = 40  # percent below the standard price
DEFAULT_MAX_PAGES = 4  # search pages read per brand, 48 results each

# A reported deal is reported again only once it is this much cheaper; Amazon
# moves prices by cents from day to day.
_FURTHER_DROP = 0.10
# ...and counts as over, so that its return is news, only this many points
# under the wanted discount — a price hovering at the line would otherwise be
# announced every other day.
_ENDED_MARGIN = 5

# Telegram refuses a message over 4096 characters
_MESSAGE_LIMIT = 3800


def search_url(brand: str, page: int, min_discount: float) -> str:
    """Amazon's shoe search for one brand.

    The percent-off refinement (p_8) is not a filter to rely on — most of what
    it returns is at full price — but it makes Amazon show each model by its
    discounted variant instead of an arbitrary one.
    """
    query = {
        "k": "schuhe",
        "rh": f"p_89:{brand},p_8:{int(min_discount)}-99",
        "page": page,
    }
    return f"{STORE}/s?{urlencode(query)}"


def scan_brand(
    scraper, brand: str, max_pages: int, min_discount: float = DEFAULT_MIN_DISCOUNT
) -> list[dict]:
    """Every search result for the brand, across up to max_pages pages."""
    items: list[dict] = []
    for page in range(1, max_pages + 1):
        soup = scraper.fetch(search_url(brand, page, min_discount))
        found = scraper.search_results(soup)
        foreign = {i["currency"] for i in found} - {CURRENCY}
        if foreign:
            raise ScrapingError(
                f"Amazon quoted prices in {'/'.join(sorted(foreign))}, not {CURRENCY}"
            )
        items.extend(found)
        if not scraper.search_has_next(soup):
            break
    return items


def _of_brand(items: list[dict], brand: str) -> list[dict]:
    """Drop the other brands' shoes Amazon mixes in as sponsored results."""
    return [i for i in items if i["title"].lower().startswith(brand.lower())]


def find_deals(models: dict, brand: str, items: list[dict], min_discount: float) -> list[dict]:
    """The models among `items` newly selling min_discount percent under standard.

    `models` is the memory, updated in place: per model, the standard price and
    the price a deal was last reported at. A model's standard price is the
    highest it has been seen at — a list price Amazon quoted for it, another
    colour or size in the same results, or any earlier run. The search shows a
    model as one variant, so its price here is the cheapest variant shown.
    """
    by_model: dict[str, list[dict]] = {}
    for found in _of_brand(items, brand):
        by_model.setdefault(_model_key(found["title"]), []).append(found)

    deals = []
    for key, variants in by_model.items():
        cheapest = min(variants, key=lambda v: v["price"])
        seen = [v["price"] for v in variants] + [
            v["list_price"] for v in variants if v["list_price"]
        ]
        model = models.setdefault(key, {"name": cheapest["title"], "high": 0})
        model["high"] = max(model["high"], *seen)

        price = cheapest["price"]
        discount = (1 - price / model["high"]) * 100
        reported = model.get("notified")
        if discount >= min_discount:
            if reported is None or price <= reported * (1 - _FURTHER_DROP):
                model["notified"] = price
                deals.append(
                    {
                        "name": cheapest["title"],
                        "asin": cheapest["asin"],
                        "price": price,
                        "standard": model["high"],
                        "discount": discount,
                    }
                )
        elif discount < min_discount - _ENDED_MARGIN:
            model.pop("notified", None)
    return deals


def _model_key(title: str) -> str:
    return re.sub(r"\s+", " ", title).strip().lower()


def format_messages(brand: str, deals: list[dict]) -> list[str]:
    """Telegram messages listing the deals, split to fit Telegram's limit."""
    if not deals:
        return []
    header = f"🏷 <b>{html.escape(brand)}</b> — far below the standard price\n"
    blocks = [
        f'\n<a href="{STORE}/dp/{d["asin"]}">{html.escape(d["name"])}</a>\n'
        f'<b>{d["price"]:.2f} {CURRENCY}</b> · standard {d["standard"]:.2f} '
        f'(−{d["discount"]:.0f}%)\n'
        for d in sorted(deals, key=lambda d: -d["discount"])
    ]
    messages = [header]
    for block in blocks:
        if len(messages[-1]) + len(block) > _MESSAGE_LIMIT:
            messages.append(header)
        messages[-1] += block
    return messages


def run(config: dict, scraper, models: dict, send, errors: list[str]) -> None:
    """Scan every configured brand, sending new deals as they are found."""
    min_discount = config.get("min_discount", DEFAULT_MIN_DISCOUNT)
    max_pages = config.get("max_pages", DEFAULT_MAX_PAGES)

    for brand in config.get("brands") or []:
        try:
            items = scan_brand(scraper, brand, max_pages, min_discount)
        except Exception as exc:
            # Amazon turning us away is not about this brand: asking for the
            # next one only deepens the block, for the price checker too.
            errors.append(f"⚠️ deals, {brand}: {exc} — scan stopped")
            break

        if not _of_brand(items, brand):
            errors.append(f"⚠️ deals: Amazon lists no shoes for “{brand}” — check the name")
            continue

        for message in format_messages(brand, find_deals(models, brand, items, min_discount)):
            send(message)


def load_models() -> dict:
    if DEALS_FILE.exists():
        return json.loads(DEALS_FILE.read_text(encoding="utf-8"))
    return {}


def save_models(models: dict) -> None:
    DEALS_FILE.parent.mkdir(exist_ok=True)
    DEALS_FILE.write_text(
        json.dumps(models, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8"
    )


def main() -> None:
    config = load_config().get("deals")
    if not config:
        return

    models = load_models()
    errors: list[str] = []
    run(config, AmazonScraper(), models, send_telegram, errors)
    save_models(models)

    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        send_telegram("⚠️ <b>Deal scan</b>\n" + "\n".join(html.escape(e) for e in errors))


if __name__ == "__main__":
    main()
