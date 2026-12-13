# Checking a paired comparison

Use this only for an aggregate metric measured on matched, independent units. In a simulation the independent unit might be an entire matched seed. Observations from checkpoints of that seed stay together throughout the comparison.

## Prepare the evidence

1. Record the question, comparison arms, metric, preferred direction, checkpoint order, pairing, exposure budget, exclusions, failure handling, and primary contrast **before** examining outcomes. Record what state can carry over, what is held fixed, and any engineering interventions. Keep a separate, dated copy of that design.
2. Use one precomputed finite value per pair, arm and checkpoint. All declared cells, including intermediate checkpoints and extra arms, must be present exactly once. If a run failed, document it and resolve the analysis policy before comparing. Never silently drop the pair or invent a score.
3. Save the resampling indices used for the analysis. The rows must use the same ordered list of pairs as the plan. Check independence, scope, sample size, the original randomization method and possible selection effects separately.
4. Record the SHA-256 of the exact metrics and draw files in a copy of the [example plan](examples/plan.json). Record the plan hash with the output. Hashes bind bytes to a particular comparison. They do not establish when decisions were made.

Keep real work in a separate private directory. The example contains fabricated numbers solely for testing. No experiment, model, credentials, network or package installation is needed.

## Three inputs

- **Plan** is a UTF-8 JSON object. Use exactly the keys in the example. Version is the integer 1. Labels use up to 96 ASCII letters, digits, dots, hyphens or underscores and start with a letter or digit. Stage is `pilot`, `confirmatory` or `exploratory`. Prefer is `lower` or `higher` and does not change the subtraction order. The stage is supplied by the caller. Use `exploratory` when an analysis was chosen after seeing outcomes.
- **Metrics** is a UTF-8 CSV with the exact header `pair,arm,checkpoint,value`. The first three columns use the labels in the plan, without whitespace padding. Rows can be in any order. Values use decimal or scientific notation and are analyzed in binary64. Integer literals that cannot be represented exactly, nonfinite values and nonzero values rounded to zero are rejected.
- **Draws** is a headerless UTF-8 CSV. Each row contains exactly one zero-based index per pair. `0` means the first pair listed in the plan. Repeats are intentional when sampling with replacement. Each row selects the same pair indices across all arms and times. The checker accepts a supplied index table. It cannot validate how it was generated.

The plan is limited to 256 KiB, the table to 16 MiB and the draws to 32 MiB. Plans support 2–1,000 pairs, 2–32 arms, 1–64 checkpoints, at most 250,000 cells and 2–100,000 resamples with at most 5 million indices. These are implementation bounds. The smallest accepted examples are only useful as tests.

## Interpret the receipt

For each pair, `difference` is left minus right at the **last listed checkpoint**. For `change_in_difference`, subtract the first checkpoint’s gap from that last gap. This preserves the pairing even if values are strongly correlated across checkpoints.

The command reports an unweighted arithmetic mean and a percentile interval using the 2.5th and 97.5th percentiles of whole-pair draw means. Quantiles use linear interpolation at (number of draws − 1) × probability. The interval is conditional on the available pairs and fixed selection choices. This is a single comparison. There is no correction for multiple testing, retraining, evaluation of raw predictions or certification of experimental validity.

A successful check prints JSON on standard output and exits with 0. A rejected input exits with 2. Keep the input checksums, plan and software revision alongside the saved receipt. An interval containing zero leaves the sign unresolved under this summary. An equivalence claim would require an appropriate design and margin.

## Hand calculation for the example

| Pair | Early gap | Late gap | Change |
| --- | ---: | ---: | ---: |
| p1 | 2 | 1 | −1 |
| p2 | −2 | −5 | −3 |
| p3 | 0 | 1 | 1 |

The mean change is −1. The example includes every ordered length-three resample from three pairs, so there are 27 equally weighted rows. The percentile interval rounds to [−2.566667, 0.566667]. Changing the sign convention reverses both endpoints and swaps their order. The automated tests check this and reject incomplete inputs.
