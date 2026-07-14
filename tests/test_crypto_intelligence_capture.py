from trading_ai.crypto_intelligence_capture import JsonlCryptoIntelligenceStore


def test_crypto_intelligence_store_appends_only_new_symbol_timestamps(tmp_path):
    store = JsonlCryptoIntelligenceStore(str(tmp_path / "crypto_intelligence.jsonl"))
    observations = [
        {
            "symbol": "BTCUSD",
            "captured_at": "2026-06-02T10:15:00",
            "features": {"mark_price": 71000},
            "advisory_signals": [],
        },
        {
            "symbol": "ETHUSD",
            "captured_at": "2026-06-02T10:15:00",
            "features": {"mark_price": 2500},
            "advisory_signals": [],
        },
    ]

    assert store.append_new(observations) == 2
    assert store.append_new(observations) == 0
    assert len(store.read_all()) == 2
