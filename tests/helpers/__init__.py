"""Non-test helper package for MIP test suites.

Modules inside `tests/helpers/` intentionally avoid the `test_*.py` naming
convention and never define `test_*` functions so pytest cannot collect them
as standalone tests when imported across test suites.
"""
