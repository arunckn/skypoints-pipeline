import pytest
import yaml

from skypoints import sqlgen
from skypoints.config import Country, load_config

CFG = load_config()


def test_conflicting_country_alias_is_rejected(cfg_copy):
    path = cfg_copy / "countries.yml"
    data = yaml.safe_load(path.read_text())
    data["countries"].append({"code": "XYZ", "name": "Xyz", "table": "table_xyz", "aliases": ["IN"]})  # IN belongs to IND
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match="alias 'IN'"):
        load_config(cfg_copy)


def test_ca_is_not_an_alias_of_canada():
    """'CA' is also California's state code; mapping it to Canada would misroute US members."""
    aliases = {a for c in CFG.countries for a in c.aliases}
    assert "CA" not in aliases and {"PHIL", "AU", "USA", "IND", "CAN"} <= aliases


def test_unsafe_table_identifier_is_refused():
    bad = Country(code="BAD", name="Bad", table="x; DROP TABLE core.redemption", aliases=("BAD",))
    with pytest.raises(ValueError, match="unsafe SQL identifier"):
        sqlgen.country_table_ddl(bad, "postgres")


def test_date_expr_pads_seven_digit_values_and_tries_formats_in_order():
    expr = sqlgen.date_expr("dob_raw", ("DDMMYYYY", "YYYYMMDD"))
    assert expr.startswith("COALESCE(")
    assert "LPAD(dob_raw, 8, '0')" in expr
    assert expr.index("'DDMMYYYY'") < expr.index("'YYYYMMDD'")


def test_render_fails_loudly_on_missing_parameter():
    with pytest.raises(KeyError):
        sqlgen.render("postgres", "21_row_code_check", load_id="x")


def test_one_table_per_country_in_the_generated_script():
    script = sqlgen.schema_script(CFG, "snowflake")
    for c in CFG.countries:
        assert f"CREATE TABLE IF NOT EXISTS core.{c.table}" in script
    assert "CLUSTER BY" in script and "TIMESTAMP_LTZ" in script
    assert "CREATE OR REPLACE VIEW core.v_member_all" in script


def test_templates_have_no_unescaped_dollar_signs():
    """A bare $ in a template (e.g. a regex anchor) must be written $$ or substitution fails."""
    import re
    from string import Template
    for path in (sqlgen.SQL_DIR / "common" / "transform").glob("*.sql"):
        names = set(re.findall(r"\$\{(\w+)\}", path.read_text()))
        Template(path.read_text()).substitute({n: "x" for n in names})   # no stray '$' left unescaped
