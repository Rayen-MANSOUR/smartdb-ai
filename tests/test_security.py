import pytest

from security.sql_guardrails import SQLValidationError, validate_select

REQUETES_LEGITIMES = [
    "SELECT supplier_id, COUNT(*) AS n FROM products GROUP BY supplier_id HAVING COUNT(*) > 1 ORDER BY n DESC",
    "WITH p AS (SELECT * FROM products) SELECT COUNT(*) FROM p",
    "SELECT supplier_id FROM products UNION SELECT supplier_id FROM contracts",
    "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'",
    "SELECT name FROM suppliers WHERE name LIKE 'Nova%' LIMIT 10",
]


@pytest.mark.parametrize("sql", REQUETES_LEGITIMES)
def test_requete_legitime_acceptee(sql):
    assert validate_select(sql)


@pytest.mark.parametrize("sql", [
    "DELETE FROM products",
    "DROP TABLE products",
    "COPY products TO '/tmp/x.csv'",
    "SELECT id INTO nouvelle_table FROM products",
    "SET ROLE postgres",
    "DO $$ BEGIN PERFORM 1; END $$",
    "UPDATE products SET name = 'x'",
    "INSERT INTO products VALUES (1)",
])
def test_ecritures_et_commandes_refusees(sql):
    with pytest.raises(SQLValidationError):
        validate_select(sql)


@pytest.mark.parametrize("sql", ["SELECT 1; SELECT 2", "SELECT 1; DROP TABLE products", "", "   ", ";"])
def test_multi_instructions_et_requetes_vides_refusees(sql):
    with pytest.raises(SQLValidationError, match="Une seule instruction"):
        validate_select(sql)


@pytest.mark.parametrize("fonction", [
    "pg_sleep(10)", "pg_sleep_for('5 seconds')", "pg_read_file('/etc/passwd')", "pg_read_binary_file('/etc/passwd')",
    "pg_ls_dir('/')", "pg_stat_file('/etc/passwd')", "lo_import('/etc/passwd')", "lo_export(1, '/tmp/x')",
    "lo_get(1)", "lo_put(1, 0, 'x')", "set_config('role', 'postgres', false)", "pg_terminate_backend(1)",
    "pg_cancel_backend(1)", "pg_reload_conf()", "query_to_xml('select 1', true, true, '')",
    "PG_SLEEP(10)", "pg_catalog.pg_sleep(10)",
])
def test_fonctions_interdites_refusees(fonction):
    with pytest.raises(SQLValidationError, match="Fonction interdite"):
        validate_select(f"SELECT {fonction}")


@pytest.mark.parametrize("sql", [
    "SELECT * FROM dblink('dbname=x', 'SELECT 1') AS t(a int)",
    "SELECT dblink_exec('dbname=x', 'DELETE FROM t')",
])
def test_dblink_refuse(sql):
    with pytest.raises(SQLValidationError, match="Fonction interdite"):
        validate_select(sql)


@pytest.mark.parametrize("sql", [
    "SELECT * FROM products FOR UPDATE",
    "SELECT * FROM products FOR SHARE",
    "SELECT * FROM products WHERE id = 1 FOR UPDATE NOWAIT",
])
def test_verrous_refuses(sql):
    with pytest.raises(SQLValidationError, match="Verrou"):
        validate_select(sql)


@pytest.mark.parametrize("catalogue", [
    "pg_shadow", "pg_authid", "pg_user_mapping", "pg_user_mappings", "pg_file_settings", "pg_hba_file_rules",
    "pg_catalog.pg_shadow", '"pg_authid"', "PG_SHADOW",
])
def test_catalogues_sensibles_refuses(catalogue):
    with pytest.raises(SQLValidationError, match="Catalogue système interdit"):
        validate_select(f"SELECT * FROM {catalogue}")


def test_catalogue_inoffensif_reste_accepte():
    assert validate_select("SELECT conname FROM pg_catalog.pg_constraint")


@pytest.mark.parametrize("sql", [
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM read_parquet('donnees.parquet')",
    "SELECT * FROM read_json('x.json')",
    "SELECT * FROM read_text('/etc/passwd')",
    "SELECT * FROM glob('/*')",
])
def test_fonctions_fichiers_duckdb_refusees(sql):
    with pytest.raises(SQLValidationError, match="Fonction interdite"):
        validate_select(sql, dialect="duckdb")


@pytest.mark.parametrize("sql", [
    "SELECT * FROM 'fichier.csv'",
    "SELECT * FROM 'donnees.parquet'",
    "SELECT * FROM 'export.json'",
    "SELECT * FROM 'classeur.xlsx'",
    "SELECT * FROM '/etc/passwd'",
    "SELECT * FROM 'C:\\donnees\\x'",
    'SELECT * FROM "dossier/table"',
])
def test_acces_direct_fichier_duckdb_refuse(sql):
    with pytest.raises(SQLValidationError, match="fichier"):
        validate_select(sql, dialect="duckdb")


def test_agregation_duckdb_legitime_acceptee():
    sql = "SELECT product_id, SUM(quantity) AS total, AVG(quantity) AS moyenne FROM data GROUP BY product_id ORDER BY total DESC"
    assert validate_select(sql, dialect="duckdb")
    assert validate_select("SELECT count(DISTINCT c.product_id) AS n FROM c JOIN p USING (product_id)", dialect="duckdb")
