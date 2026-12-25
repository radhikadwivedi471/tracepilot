# Runbook: Python Dependency Failures

## Symptoms

- `ModuleNotFoundError: No module named 'torchvision'` or another package
- `ImportError: cannot import name ... from ...`
- `Could not find a version that satisfies the requirement`
- `No matching distribution found` or `ResolutionImpossible`
- CI installs succeed locally but fail on a clean runner or different Python version.

## Triage

1. Identify the import name, distribution name, and Python interpreter used by the failing command.
2. Check whether the package is declared in `pyproject.toml`, requirements files, or environment manifests.
3. Confirm the CI job installed the project with the same extras and Python version used locally.
4. For GPU packages, verify the wheel index and CUDA compatibility; CPU-only runners cannot install GPU-only builds unless configured.

## Common Fixes

- Add the missing distribution to the appropriate dependency group and lock or bound its version.
- Use the correct import path for the package (for example `PIL` from Pillow, `sklearn` from scikit-learn, `yaml` from PyYAML).
- Install optional extras explicitly in CI, for example `pip install -e ".[dev]"`.
- Avoid unpinned floating versions that resolve differently across dates or Python versions.
- Ensure the failing command runs through the same virtual environment or interpreter as the installation step.
- For internal packages, verify index URL and credentials are configured through secrets, never committed files.

## Verification

Reinstall from a clean environment with the project's documented install command, then re-run the failing import or command. Confirm the module imports and the original failing step exits with status 0.
