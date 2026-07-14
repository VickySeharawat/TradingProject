from trading_ai.nifty_equity_universe import build_nifty50_under_price_universe


def test_filters_nifty_constituents_below_price_ceiling(tmp_path):
    constituent_file = tmp_path / "nifty.json"
    constituent_file.write_text(
        '{"constituents": ['
        '{"symbol": "A", "sector": "X"},'
        '{"symbol": "B", "sector": "X"}'
        ']}',
        encoding="utf-8",
    )

    class Client:
        def resolve_eq(self, symbol):
            return {"A": "nse_cm:1", "B": "nse_cm:2"}[symbol]

        def subscribe(self, instrument_key):
            pass

        def quotes(self):
            return {
                "nse_cm:1": {"data": {"ltp": "999"}},
                "nse_cm:2": {"data": {"ltp": "1001"}},
            }

        def refresh_quotes(self):
            return self.quotes()

    assert build_nifty50_under_price_universe(
        str(constituent_file),
        client=Client(),
        warmup_seconds=0,
    ) == {"A": "nse_cm:1"}
