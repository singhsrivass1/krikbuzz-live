import unittest
from unittest.mock import patch
import httpx
from app.main import ProviderBudget


class BudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_rolling_windows(self):
        budget = ProviderBudget()
        req = httpx.Request("POST", "https://example.invalid")
        with patch("app.main.time") as clock:
            for i in range(95):
                clock.monotonic.return_value = (i // 9) * 61
                await budget.reserve(req)
                if i == 8:
                    with self.assertRaises(httpx.RequestError):
                        await budget.reserve(req)
            clock.monotonic.return_value = 800
            with self.assertRaises(httpx.RequestError):
                await budget.reserve(req)
            clock.monotonic.return_value = 86400
            await budget.reserve(req)
