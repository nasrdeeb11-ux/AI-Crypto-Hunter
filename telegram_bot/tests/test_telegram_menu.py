import unittest

import bot


class TelegramMenuTests(unittest.TestCase):
    def test_main_menu_has_detail_pages_for_all_sections(self):
        keyboard = bot.main_menu().inline_keyboard
        callbacks = [button.callback_data for row in keyboard for button in row]
        expected = {
            "page:markets", "page:signals", "page:radar", "page:orderflow", "page:backtest",
            "page:quant", "page:portfolio", "page:performance", "page:trades",
            "page:alerts",
        }
        self.assertTrue(expected.issubset(set(callbacks)))
        portfolio_page = bot.section_page("portfolio")[1].inline_keyboard
        portfolio_callbacks = [button.callback_data for row in portfolio_page for button in row]
        self.assertIn("wallet:half", portfolio_callbacks)
        self.assertIn("wallet:custom", portfolio_callbacks)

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
