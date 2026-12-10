"""Validation SQL : SELECT uniquement, une seule instruction."""
import sqlglot
from sqlglot import exp

MAX_ROWS = 200

_FORBIDDEN = (
    exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter,
    exp.Command, exp.Merge, exp.TruncateTable, exp.Grant, exp.Copy,
)


_FORBIDDEN_FUNCTIONS = frozenset({
    # PostgreSQL : attente, lecture de fichiers serveur, objets volumineux, configuration, sessions, accès distants
    "pg_sleep", "pg_sleep_for", "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file",
    "lo_import", "lo_export", "lo_get", "lo_put", "set_config",
    "pg_terminate_backend", "pg_cancel_backend", "pg_reload_conf",
    "dblink", "dblink_exec", "query_to_xml",
    # DuckDB : lecture de fichiers
    "read_csv", "read_parquet", "read_json", "read_text", "glob",
})

_FORBIDDEN_CATALOGS = frozenset({
    "pg_shadow", "pg_authid", "pg_user_mapping", "pg_user_mappings", "pg_file_settings", "pg_hba_file_rules",
})

_FILE_SUFFIXES = (".csv", ".parquet", ".json", ".xlsx")


class SQLValidationError(ValueError):
    pass


def _function_name(node: exp.Func) -> str:
    return (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()


def validate_select(sql: str, dialect: str = "postgres") -> str:
    """Retourne le SQL normalisé, ou lève SQLValidationError."""
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except sqlglot.errors.ParseError as e:
        raise SQLValidationError(f"SQL invalide : {e}") from e
    if len(statements) != 1:
        raise SQLValidationError("Une seule instruction autorisée.")
    stmt = statements[0]
    if not isinstance(stmt, (exp.Select, exp.Union, exp.With)) and not stmt.find(exp.Select):
        raise SQLValidationError("Seules les requêtes SELECT sont autorisées.")
    if isinstance(stmt, _FORBIDDEN) or stmt.find(*_FORBIDDEN):
        raise SQLValidationError("Opération d'écriture interdite.")
    if stmt.find(exp.Into):
        raise SQLValidationError("SELECT INTO interdit.")
    if stmt.find(exp.Lock):
        raise SQLValidationError("Verrou de lignes interdit (FOR UPDATE / FOR SHARE).")
    for func in stmt.find_all(exp.Func):
        if _function_name(func) in _FORBIDDEN_FUNCTIONS:
            raise SQLValidationError(f"Fonction interdite : {_function_name(func)}.")
    for table in stmt.find_all(exp.Table):
        name = table.name.lower()
        if name in _FORBIDDEN_CATALOGS:
            raise SQLValidationError(f"Catalogue système interdit : {name}.")
        if name and ("/" in name or "\\" in name or name.endswith(_FILE_SUFFIXES)):
            raise SQLValidationError("Accès direct à un fichier interdit.")
    return stmt.sql(dialect=dialect)
