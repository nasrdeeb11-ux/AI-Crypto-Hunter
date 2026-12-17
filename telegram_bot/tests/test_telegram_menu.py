import unittest
from pathlib import Path

import bot


class TelegramMenuTests(unittest.TestCase):
    def test_main_menu_launches_branded_mini_app(self):
        keyboard = bot.main_menu().inline_keyboard
        buttons = [button for row in keyboard for button in row]
        self.assertEqual(len(buttons), 1)
        launcher = buttons[0]
        if bot.WEBAPP_URL:
            self.assertIsNotNone(launcher.web_app)
            self.assertEqual(launcher.web_app.url, bot.WEBAPP_URL)
        else:
            self.assertEqual(launcher.callback_data, "page:portfolio")

        html = Path(__file__).parents[1].joinpath("webapp.html").read_text(encoding="utf-8")
        for section in ("portfolio", "markets", "radar", "signals", "orderflow",
                        "backtest", "quant", "performance", "trades", "alerts"):
            with self.subTest(section=section):
                self.assertIn(f'data-page="{section}"', html)

    def test_each_detail_page_has_action_and_home_navigation(self):
        for section in bot.SECTION_PAGES:
            with self.subTest(section=section):
                page = bot.section_page(section)
                self.assertIsNotNone(page)
                message, markup = page
                self.assertIn("تداول تجريبي فقط", message)
                callbacks = [button.callback_data for row in markup.inline_keyboard for button in row]
                self.assertIn("menu:home", callbacks)
                self.assertGreaterEqual(len(callbacks), 2)

    def test_unknown_detail_page_is_ignored(self):
        self.assertIsNone(bot.section_page("not-a-section"))


if __name__ == "__main__":
    unittest.main()
