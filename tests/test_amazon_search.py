import unittest

from bs4 import BeautifulSoup

from scrapers.amazon import AmazonScraper, BotBlockedError
from scrapers.base import ScrapingError


def _price(text: str) -> str:
    return (
        f'<span class="a-price"><span class="a-offscreen">{text}</span>'
        f'<span aria-hidden="true">{text}</span></span>'
    )


def _list_price(label: str, text: str) -> str:
    # Amazon repeats the crossed-out price for screen readers, outside the
    # price element itself.
    return (
        f'<span class="a-offscreen">{label} {text}</span>'
        f'<div class="a-section aok-inline-block"><span>{label}</span>'
        f'<span class="a-price a-text-price" data-a-strike="true">'
        f'<span class="a-offscreen">{text}</span><span aria-hidden="true">{text}</span>'
        f"</span></div>"
    )


def _result(asin: str, brand: str, name: str, price_html: str, extra: str = "") -> str:
    return f"""
<div data-asin="{asin}" data-component-type="s-search-result">
 <div data-cy="title-recipe">
  <div class="a-row"><h2 class="a-size-mini s-line-clamp-1"><span>{brand}</span></h2></div>
  <a href="/x/dp/{asin}/ref=sr_1_1"><h2 aria-label="{name}"><span>{name}</span></h2></a>
 </div>
 <div data-cy="price-recipe"><a href="/x/dp/{asin}">{price_html}</a></div>
 {extra}
</div>"""


def _page(*results: str, pagination: str = "") -> BeautifulSoup:
    return BeautifulSoup(
        f'<div id="search"><div class="s-main-slot">{"".join(results)}</div>{pagination}</div>',
        "lxml",
    )


class SearchResultsTest(unittest.TestCase):
    def test_reads_the_price_and_the_crossed_out_list_price(self):
        soup = _page(
            _result(
                "B07VPR1KLQ",
                "Camper",
                "Herren Runner Four K100226Sneaker",
                _price("52,14\xa0€") + _list_price("UVP:", "136,14\xa0€"),
            )
        )
        self.assertEqual(
            AmazonScraper.search_results(soup),
            [
                {
                    "asin": "B07VPR1KLQ",
                    "title": "Camper Herren Runner Four K100226Sneaker",
                    "price": 52.14,
                    "list_price": 136.14,
                    "currency": "EUR",
                }
            ],
        )

    def test_a_result_at_its_normal_price_has_no_list_price(self):
        soup = _page(_result("B0837957YK", "Camper", "Herren Chasis Sneaker", _price("82,61\xa0€")))
        self.assertIsNone(AmazonScraper.search_results(soup)[0]["list_price"])

    def test_a_result_nobody_sells_right_now_is_left_out(self):
        soup = _page(
            _result("B000000001", "Camper", "Herren Pelotas", ""),
            _result("B0837957YK", "Camper", "Herren Chasis Sneaker", _price("82,61\xa0€")),
        )
        self.assertEqual([r["asin"] for r in AmazonScraper.search_results(soup)], ["B0837957YK"])

    def test_the_faster_delivery_offer_is_not_the_price(self):
        faster = f'<div data-cy="multi-offer-display">Schnellere Lieferung {_price("85,91 €")}</div>'
        soup = _page(
            _result("B0FFBHFYXQ", "Camper", "Herren Peu Touring", _price("79,15\xa0€"), extra=faster)
        )
        self.assertEqual(AmazonScraper.search_results(soup)[0]["price"], 79.15)

    def test_currency_is_the_one_the_price_is_quoted_in(self):
        # amazon.de quotes dollars to some sessions
        soup = _page(
            _result(
                "B0FFBNTHRR",
                "Camper",
                "Herren Peu Path+",
                _price("69,01\xa0USD") + _list_price("Statt:", "74,40\xa0USD"),
            )
        )
        result = AmazonScraper.search_results(soup)[0]
        self.assertEqual(
            (result["price"], result["list_price"], result["currency"]), (69.01, 74.4, "USD")
        )

    def test_a_search_with_no_matches_is_an_empty_list(self):
        self.assertEqual(AmazonScraper.search_results(_page()), [])

    def test_a_page_that_is_not_a_search_page_is_an_error(self):
        soup = BeautifulSoup("<html><body><p>Tut uns leid</p></body></html>", "lxml")
        with self.assertRaises(ScrapingError):
            AmazonScraper.search_results(soup)


class SearchPaginationTest(unittest.TestCase):
    def test_more_pages_while_the_next_link_is_live(self):
        soup = _page(
            pagination='<a class="s-pagination-item s-pagination-next" href="/s?page=2">Weiter</a>'
        )
        self.assertTrue(AmazonScraper.search_has_next(soup))

    def test_last_page_shows_next_disabled(self):
        soup = _page(
            pagination=(
                '<span aria-disabled="true" '
                'class="s-pagination-item s-pagination-next s-pagination-disabled">Weiter</span>'
            )
        )
        self.assertFalse(AmazonScraper.search_has_next(soup))


class SessionCurrencyTest(unittest.TestCase):
    def setUp(self):
        self._saved = dict(AmazonScraper._sessions)
        AmazonScraper._sessions.clear()

    def tearDown(self):
        AmazonScraper._sessions.clear()
        AmazonScraper._sessions.update(self._saved)

    def test_a_new_session_asks_for_the_storefront_s_own_currency(self):
        # Left to itself Amazon picks one per session, dollars included, and
        # every price is then recorded under the wrong currency.
        wanted = {
            "https://www.amazon.de/dp/B09NQR2CPM": "EUR",
            "https://www.amazon.co.uk/dp/B09NQR2CPM": "GBP",
            "https://www.amazon.com/dp/B09NQR2CPM": "USD",
        }
        for url, currency in wanted.items():
            session = AmazonScraper._session(url)
            self.assertEqual(session.cookies.get("i18n-prefs"), currency, url)


class _Response:
    status_code = 200
    ok = True

    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


class _Session:
    def __init__(self, text):
        self.text = text
        self.requests = 0

    def get(self, url, **kwargs):
        self.requests += 1
        return _Response(self.text)


# The script-only page Amazon answers with once it has decided we are a bot.
# Nothing in it can be answered without running its JavaScript.
INTERSTITIAL = """<html><head><title>&nbsp;</title></head><body><script>
var i = 1796638100; var j = i + Number("1853" + "20641");
function triggerInterstitialChallenge() {var xhr = new XMLHttpRequest();
xhr.open("POST", "/_sec/verify?provider=interstitial", false);
xhr.send(JSON.stringify({"bm-verify": "AAQAAAAL", "pow": j}));}
</script></body></html>"""


class ScriptChallengeTest(unittest.TestCase):
    def test_script_challenge_is_a_block_and_is_not_retried(self):
        scraper = AmazonScraper()
        scraper._DELAY = (0, 0)
        session = _Session(INTERSTITIAL)
        with self.assertRaises(BotBlockedError):
            scraper._fetch_page(session, "https://www.amazon.de/s?k=schuhe")
        self.assertEqual(session.requests, 1)


if __name__ == "__main__":
    unittest.main()
