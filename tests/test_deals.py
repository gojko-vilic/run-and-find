import unittest
from urllib.parse import parse_qs, urlparse


import deals
from scrapers.amazon import BotBlockedError
from scrapers.base import ScrapingError


def item(asin, title, price, list_price=None, currency="EUR"):
    return {
        "asin": asin,
        "title": title,
        "price": price,
        "list_price": list_price,
        "currency": currency,
    }


RUNNER = "Camper Herren Runner Four K100226Sneaker"


class FindDealsTest(unittest.TestCase):
    def test_price_far_below_the_list_price_is_a_deal(self):
        found = deals.find_deals({}, "Camper", [item("B07VPR1KLQ", RUNNER, 52.14, 136.14)], 40)
        self.assertEqual(len(found), 1)
        deal = found[0]
        self.assertEqual(
            (deal["name"], deal["asin"], deal["price"], deal["standard"]),
            (RUNNER, "B07VPR1KLQ", 52.14, 136.14),
        )
        self.assertAlmostEqual(deal["discount"], 61.7, places=1)

    def test_a_small_markdown_is_not_a_deal(self):
        found = deals.find_deals(
            {}, "Camper", [item("B0FFBNTHRR", "Camper Herren Peu Path+", 63.53, 68.50)], 40
        )
        self.assertEqual(found, [])

    def test_exactly_the_wanted_discount_counts(self):
        found = deals.find_deals({}, "Camper", [item("B000000001", "Camper Pix", 60.0, 100.0)], 40)
        self.assertEqual(len(found), 1)

    def test_another_variant_of_the_model_sets_the_standard_price(self):
        # No list price anywhere: the dearer colour is what the model costs
        found = deals.find_deals(
            {},
            "Camper",
            [item("B00000000A", "Camper Brutus", 200.0), item("B00000000B", "Camper Brutus", 110.0)],
            40,
        )
        self.assertEqual(
            [(d["asin"], d["price"], d["standard"]) for d in found], [("B00000000B", 110.0, 200.0)]
        )

    def test_the_standard_price_is_remembered_from_earlier_runs(self):
        models = {}
        first = deals.find_deals(models, "Camper", [item("B00000000A", "Camper Brutus", 200.0)], 40)
        later = deals.find_deals(models, "Camper", [item("B00000000A", "Camper Brutus", 110.0)], 40)
        self.assertEqual(first, [])
        self.assertEqual([(d["price"], d["standard"]) for d in later], [(110.0, 200.0)])

    def test_a_deal_is_reported_once(self):
        models = {}
        items = [item("B07VPR1KLQ", RUNNER, 52.14, 136.14)]
        deals.find_deals(models, "Camper", items, 40)
        self.assertEqual(deals.find_deals(models, "Camper", items, 40), [])

    def test_a_deal_that_got_clearly_cheaper_is_reported_again(self):
        models = {}
        deals.find_deals(models, "Camper", [item("B07VPR1KLQ", RUNNER, 52.14, 136.14)], 40)
        jitter = deals.find_deals(models, "Camper", [item("B07VPR1KLQ", RUNNER, 51.0, 136.14)], 40)
        cheaper = deals.find_deals(models, "Camper", [item("B07VPR1KLQ", RUNNER, 45.0, 136.14)], 40)
        self.assertEqual(jitter, [])
        self.assertEqual([d["price"] for d in cheaper], [45.0])

    def test_a_deal_that_ended_and_came_back_is_reported_again(self):
        models = {}
        deals.find_deals(models, "Camper", [item("B07VPR1KLQ", RUNNER, 52.14, 136.14)], 40)
        deals.find_deals(models, "Camper", [item("B07VPR1KLQ", RUNNER, 130.0)], 40)
        back = deals.find_deals(models, "Camper", [item("B07VPR1KLQ", RUNNER, 52.14)], 40)
        self.assertEqual([d["price"] for d in back], [52.14])

    def test_another_brand_s_shoe_in_the_results_is_ignored(self):
        # Sponsored results are not held to the brand filter
        found = deals.find_deals(
            {}, "Camper", [item("B00000000G", "Geox Herren U Nebula", 40.0, 120.0)], 40
        )
        self.assertEqual(found, [])


class _Pages:
    """Stands in for the scraper: serves canned search results page by page."""

    def __init__(self, pages):
        self.pages = pages
        self.urls = []

    def fetch(self, url):
        self.urls.append(url)
        return len(self.urls) - 1

    def search_results(self, index):
        page = self.pages[index]
        if isinstance(page, Exception):
            raise page
        return page

    def search_has_next(self, index):
        return index + 1 < len(self.pages)


class ScanBrandTest(unittest.TestCase):
    def test_reads_every_page_of_the_search(self):
        scraper = _Pages([[item("B00000000A", "Camper A", 50.0)], [item("B00000000B", "Camper B", 60.0)]])
        found = deals.scan_brand(scraper, "Camper", max_pages=5)
        self.assertEqual([i["asin"] for i in found], ["B00000000A", "B00000000B"])
        self.assertEqual(len(scraper.urls), 2)

    def test_stops_at_the_page_limit(self):
        scraper = _Pages([[item(f"B0000000{n:02d}", "Camper A", 50.0)] for n in range(6)])
        deals.scan_brand(scraper, "Camper", max_pages=3)
        self.assertEqual(len(scraper.urls), 3)

    def test_asks_amazon_de_for_the_brand_s_discounted_shoes_page_by_page(self):
        scraper = _Pages([[item("B00000000A", "Steve Madden A", 50.0)]] * 2)
        deals.scan_brand(scraper, "Steve Madden", max_pages=2)
        url = urlparse(scraper.urls[1])
        query = parse_qs(url.query)
        self.assertEqual(url.hostname, "www.amazon.de")
        self.assertIn("p_89:Steve Madden", query["rh"][0].split(","))
        self.assertEqual(query["page"], ["2"])

    def test_prices_in_another_currency_are_refused(self):
        # A remembered standard price in euros means nothing next to dollars
        scraper = _Pages([[item("B00000000A", "Camper A", 69.01, 74.40, currency="USD")]])
        with self.assertRaises(ScrapingError):
            deals.scan_brand(scraper, "Camper", max_pages=1)


def deal(n=1, name=RUNNER):
    return {
        "name": name,
        "asin": f"B0000{n:05d}",
        "price": 52.14,
        "standard": 136.14,
        "discount": 61.7,
    }


class FormatMessagesTest(unittest.TestCase):
    def test_no_deals_no_message(self):
        self.assertEqual(deals.format_messages("Camper", []), [])

    def test_a_deal_links_the_variant_and_shows_price_standard_and_discount(self):
        (message,) = deals.format_messages("Camper", [deal(1)])
        self.assertIn('href="https://www.amazon.de/dp/B000000001"', message)
        self.assertIn(RUNNER, message)
        self.assertIn("52.14", message)
        self.assertIn("136.14", message)
        self.assertIn("62%", message)

    def test_a_long_list_is_split_under_telegram_s_limit_without_losing_a_deal(self):
        found = [deal(n) for n in range(1, 61)]
        messages = deals.format_messages("Camper", found)
        self.assertGreater(len(messages), 1)
        self.assertTrue(all(len(m) <= 4096 for m in messages))
        joined = "".join(messages)
        for d in found:
            self.assertEqual(joined.count(f"/dp/{d['asin']}\""), 1)

    def test_markup_in_a_title_does_not_break_the_message(self):
        (message,) = deals.format_messages("Camper", [deal(1, name="Camper Peu <Black & White>")])
        self.assertIn("Camper Peu &lt;Black &amp; White&gt;", message)


class RunTest(unittest.TestCase):
    def setUp(self):
        self.sent = []

    def test_new_deals_are_sent_and_remembered(self):
        scraper = _Pages([[item("B07VPR1KLQ", RUNNER, 52.14, 136.14)]])
        models, errors = {}, []
        deals.run({"brands": ["Camper"]}, scraper, models, self.sent.append, errors)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("B07VPR1KLQ", self.sent[0])
        self.assertEqual(errors, [])

        again = _Pages([[item("B07VPR1KLQ", RUNNER, 52.14, 136.14)]])
        deals.run({"brands": ["Camper"]}, again, models, self.sent.append, errors)
        self.assertEqual(len(self.sent), 1)

    def test_a_block_ends_the_scan_instead_of_pressing_on(self):
        scraper = _Pages(
            [
                [item("B07VPR1KLQ", RUNNER, 52.14, 136.14)],
                BotBlockedError("Amazon served a script challenge"),
                [item("B00000000C", "Clarks Desert Boot", 50.0, 150.0)],
            ]
        )
        # One page per brand, so the three pages are the three brands in turn
        scraper.search_has_next = lambda index: False
        errors = []
        deals.run(
            {"brands": ["Camper", "Steve Madden", "Clarks"]}, scraper, {}, self.sent.append, errors
        )
        self.assertEqual(len(scraper.urls), 2)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(len(errors), 1)
        self.assertIn("Steve Madden", errors[0])

    def test_a_brand_amazon_finds_nothing_for_is_reported(self):
        # Most likely a name Amazon spells differently
        scraper = _Pages([[]])
        errors = []
        deals.run({"brands": ["Campper"]}, scraper, {}, self.sent.append, errors)
        self.assertEqual(len(errors), 1)
        self.assertIn("Campper", errors[0])

    def test_the_wanted_discount_comes_from_the_config(self):
        scraper = _Pages([[item("B0DR2XRM8V", "Camper Peu Touring", 84.71, 112.94)]])
        deals.run(
            {"brands": ["Camper"], "min_discount": 20}, scraper, {}, self.sent.append, []
        )
        self.assertEqual(len(self.sent), 1)


if __name__ == "__main__":
    unittest.main()
