# Runbook: Pytest Assertion Failure

## Symptoms

- `AssertionError` in a test function such as `tests/test_model.py::test_accuracy`
- Pytest summary shows `FAILED`, `short test summary info`, and counts of failed tests.
- The test passes locally but fails in CI because of nondeterminism, ordering, or environment differences.

## Triage

1. Run only the failing test with verbose traceback: `pytest path/to/test_file.py::test_name -vv`.
2. Compare expected and actual values in the assertion; inspect the local variables printed by pytest.
3. Check whether the test depends on random seeds, system time, locale, GPU availability, network access, or test ordering.
4. Determine whether production code or the test expectation is wrong before editing either.

## Common Fixes

- Fix the production logic or return value that violates the asserted contract.
- For floating point comparisons, use `pytest.approx(expected, rel=..., abs=...)` with an appropriate tolerance.
- Seed stochastic components in fixtures with `torch.manual_seed`, `random.seed`, and `numpy.random.seed`.
- Isolate shared mutable state and filesystem writes with temporary directories and per-test fixtures.
- Mark environment-dependent tests explicitly and skip them only with a documented reason.
- Correct test data or shape assumptions so expected values are derived independently, not copied from current output.
- Update a brittle snapshot only after confirming the new behavior is intended.

## Verification

Re-run the targeted test, then the full suite for the affected module. Confirm the original failing command exits with status 0 and no previously passing tests regress.
