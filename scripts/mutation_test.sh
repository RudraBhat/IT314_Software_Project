#!/usr/bin/env bash
# Run mutation testing on the backend (scope in backend/setup.cfg).
#
# mutmut needs os.fork, so run this on Linux, macOS, WSL or in a container. It needs the backend
# requirements, mutmut, and a disposable PostGIS database that already exists, whose name ends in
# _test and whose user may create databases:
#
#   pip install -r backend/requirements.txt -r backend/requirements-dev.txt mutmut==3.8.1
#   TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/drch_mutation_test \
#     bash scripts/mutation_test.sh
#
# Extra arguments are passed to "mutmut run", for example a mutant name pattern:
#   bash scripts/mutation_test.sh 'app.security*'
set -euo pipefail

: "${TEST_DATABASE_URL:?set TEST_DATABASE_URL to a disposable database whose name ends in _test}"
export REQUIRE_DB_TESTS=0

backend="$(cd "$(dirname "$0")/../backend" && pwd)"
cd "$backend"

# mutmut runs the tests from backend/mutants/. The tests locate repository files two levels above
# themselves, which is then backend/, so give them the paths they expect for the length of the run.
cleanup() { rm -f "$backend/backend" "$backend/scripts"; }
trap cleanup EXIT
ln -sfn mutants "$backend/backend"
ln -sfn ../scripts "$backend/scripts"

# Create the schema and seed data once. Every test session then works on its own fresh copy of this
# database (see tests/conftest.py), so mutants running in parallel cannot disturb each other.
python -c "from tests import conftest; conftest._ensure_schema()"
export TEST_DB_CLONE=1

mutmut run "$@"
mutmut export-cicd-stats
echo
mutmut results
