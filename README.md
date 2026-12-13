# From Adaptive Learning to Recursive Self-Improvement

This repository is the starting point for a study connecting adaptive-learning evidence to an inherited rule-and-proposer research design. This checkout includes a small offline tool to reproduce paired comparisons and a synthetic example. Study data, results and a finalized experimental protocol are outside this release.

## Verify the example

From the repository root, use Python 3.10 or later. The checker uses only the standard library.

```sh
python3 evidence.py examples/plan.json examples/metrics.csv examples/draws.csv
python3 -m unittest discover -s tests -v
```

The three example pairs have an average change in their gap of −1. The 95% percentile interval includes zero. The checker binds the input files to checksums, rejects missing or repeated observations, and keeps each pair intact across checkpoints. See [the file format, hand calculation and interpretation limits](CHECKS.md).

## Evidence needed before the first experiment

- Record the adaptive-learning findings motivating the design, with a source and a stated limit for each finding.
- Define which rule and proposer state carry over between rounds, which information each component can access, and what remains fixed.
- Specify a matched baseline, resource budget, selection criteria, and fresh confirmation conditions before collecting outcomes.
- Preserve run configuration, source version, inputs, and analysis commands so a reader can reproduce a reported result. Record external engineering interventions separately from changes produced within the experiment.
