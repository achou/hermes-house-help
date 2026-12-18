"""The page stays put (no reload) and shows the icon everywhere; wallets show the balance only."""
import unittest

from tests.helpers import core, fresh_data, write

from house_help import page, state


class PageAndWalletTest(unittest.TestCase):
    def setUp(self):
        self.d = fresh_data()
        write(self.d, "wallets.json", {"pronto": {"balance": 525, "rewards": 100, "at": core.now().isoformat()}})

    def test_status_reports_the_wallet_balance_without_rewards(self):
        out = state.status()
        self.assertIn("Wallet Pronto: ₹525", out)
        self.assertNotIn("reward", out.lower())

    def test_page_has_no_reload_and_carries_a_png_icon(self):
        html = page.render(page.status())
        self.assertNotIn("location.reload", html)
        self.assertNotIn('id="reload"', html)
        self.assertNotIn("reward", html.lower())
        self.assertIn('<link rel="apple-touch-icon" href="data:image/png;base64,', html)
        self.assertIn('type="image/png"', html)


if __name__ == "__main__":
    unittest.main()
