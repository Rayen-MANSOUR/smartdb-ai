from agents.critic_agent import annotate, check, extract_numbers

TRACE = [{"tool": "storage_query_file", "args": {"query": "SELECT product_id, SUM(quantity) FROM data GROUP BY 1 ORDER BY 2 DESC LIMIT 3"},
          "result": '{"columns": ["product_id", "t"], "rows": [["REF-0072", 1261], ["REF-0009", 915], ["REF-0021", 905]]}'}]


def nums(text):
    return [r for r, _ in extract_numbers(text)]


def test_extract_ignores_ids_years_code_and_list_numbering():
    text = "1. REF-0072 : 1 261 en 2025\n```sql\nLIMIT 7\n```\nSupplier 4"
    assert nums(text) == ["1 261", "4"]


def test_unicode_hyphen_in_product_id():
    assert nums("REF‑0072 : 915") == ["915"]
    assert check("REF‑0072 : 1 261", TRACE)["ok"]


def test_number_formats():
    assert [v for _, v in extract_numbers("34 428 ; 34,428 ; 12,5 ; 1234.56")] == [34428, 34428, 12.5, 1234.56]


def test_grounded_answer_ok():
    v = check("Top 3 : REF-0072 (1 261), REF-0009 (915), REF-0021 (905).", TRACE)
    assert v["ok"] and v["checked"] == 4


def test_invented_number_flagged():
    v = check("REF-0072 : 1 261 unités, soit 1 500 au total.", TRACE)
    assert not v["ok"] and v["ungrounded"] == ["1 500"]
    assert "1 500" in annotate("x", v)


def test_rounding_to_two_decimals_accepted():
    trace = [{"tool": "db_execute_sql", "args": {}, "result": '{"rows": [[3.14159]]}'}]
    assert check("La moyenne est 3,14.", trace)["ok"]
    assert not check("La moyenne est 3,2.", trace)["ok"]


def test_no_numbers_is_ok():
    assert check("Aucune donnée.", [])["ok"]


def test_leading_zero_comma_is_a_decimal_not_a_thousands_separator():
    """Régression cross-05 : « 0,942 » était lu comme 942 (donc faux positif du Critic et réponse jugée fausse)."""
    assert [v for _, v in extract_numbers("corrélation 0,942 ; 0,05 ; 10,500")] == [0.942, 0.05, 10500]
    assert [v for _, v in extract_numbers("0.942 ; 0.005")] == [0.942, 0.005]


def test_french_decimal_matches_the_sql_result():
    trace = [{"tool": "database_execute_sql", "args": {"query": "SELECT corr(a, b)"}, "result": '{"rows": [[0.942]]}'}]
    assert check("La corrélation vaut 0,942.", trace)["ok"]
    assert not check("La corrélation vaut 0,95.", trace)["ok"]  # hors tolérance (±0,0051) : une vraie erreur reste détectée
