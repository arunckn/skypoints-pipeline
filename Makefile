.PHONY: setup test demo ddl-snowflake
setup:            ## install the package + dev deps
	pip install -e ".[dev]"
test:             ## unit + integration tests (needs PostgreSQL; see README)
	python -m pytest -q
demo:             ## guided run through every deliverable
	scripts/demo.sh
ddl-snowflake:    ## print the complete Snowflake DDL (incl. per-country tables)
	skypoints render-ddl --dialect snowflake
