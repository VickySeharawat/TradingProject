from trading_ai.nse_constituent_refresh import refresh_constituent_universe


def test_refreshes_official_constituent_csv_into_collector_universe(tmp_path):
    payload = (
        "Company Name,Industry,Symbol,Series,ISIN Code\n"
        "HDFC Bank Ltd.,Financial Services,HDFCBANK,EQ,INE040A01034\n"
        "ICICI Bank Ltd.,Financial Services,ICICIBANK,EQ,INE090A01021\n"
    ).encode()

    result = refresh_constituent_universe(
        index_symbol="BANKNIFTY",
        output_file=str(tmp_path / "constituents.json"),
        downloader=lambda url: payload,
    )

    assert result["source_url"].endswith("ind_niftybanklist.csv")
    assert result["weight_policy"] == "equal_weight_until_official_weights_are_available"
    assert [row["symbol"] for row in result["constituents"]] == [
        "HDFCBANK",
        "ICICIBANK",
    ]
