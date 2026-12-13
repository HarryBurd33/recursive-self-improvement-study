import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import evidence as ev

BASE = Path(__file__).resolve().parents[1] / "examples"
PLAN, TABLE, DRAWS = [(BASE / name).read_bytes() for name in ("plan.json", "metrics.csv", "draws.csv")]


def sample(table=TABLE, draws=DRAWS, **overrides):
    p = json.loads(PLAN)
    p.update(table_sha256=ev.digest(table), draws_sha256=ev.digest(draws))
    p.update(overrides)
    return ev.verify(json.dumps(p).encode(), table, draws)


class PairedChecks(unittest.TestCase):
    def test_complete_small_example(self):
        r = ev.verify(PLAN, TABLE, DRAWS)
        self.assertEqual(r["pairs"], 3)
        self.assertEqual(r["cells"], 12)
        self.assertEqual(r["mean"], -1)
        self.assertEqual(r["interval_position"], "contains_zero")
        # Changes are -1, -3, +1. The extreme draws average -3 and +1.
        # Linear interpolation takes 65% of one step toward each next value.
        self.assertAlmostEqual(r["percentile_95"][0], -3 + .65 * 2 / 3)
        self.assertAlmostEqual(r["percentile_95"][1], 1 - .65 * 2 / 3)
        self.assertNotIn("p1", json.dumps(r))

    def test_endpoint_uses_last_registered_label(self):
        r = sample(contrast="difference")
        self.assertIsNone(r["start"])
        self.assertEqual(r["mean"], -1)
        self.assertEqual(sample(contrast="difference", checkpoints=["late", "early"])["mean"], 0)

    def test_direction_reversed(self):
        a, b = sample(), sample(left="b", right="a")
        self.assertEqual(a["mean"], -b["mean"])
        for left, right in zip(a["percentile_95"], reversed(b["percentile_95"])):
            self.assertAlmostEqual(left, -right)

    def test_pairing_independent_of_csv_order(self):
        head, *rows = TABLE.splitlines(keepends=True)
        self.assertEqual(sample(table=head+b"".join(rows[::-1]))["percentile_95"], sample()["percentile_95"])

    def test_repeats_in_one_draw_preserve_pairing(self):
        r = sample(draws=b"0,0,0\n1,1,1\n", resamples=2)
        self.assertEqual(r["interval_position"], "below_zero")
        self.assertAlmostEqual(r["percentile_95"][0], -2.95)
        self.assertAlmostEqual(r["percentile_95"][1], -1.05)
        self.assertEqual(sample(draws=b"2,2,2\n2,2,2\n", resamples=2)["interval_position"], "above_zero")

    def test_hash_includes_line_endings(self):
        for a, b in [(TABLE+b"\n", DRAWS), (TABLE, DRAWS.replace(b"\n", b"\r\n"))]:
            with self.assertRaisesRegex(ValueError, "checksum"):
                ev.verify(PLAN, a, b)

    def test_utf8_bom_and_crlf_when_registered(self):
        self.assertEqual(sample(table=b"\xef\xbb\xbf"+TABLE.replace(b"\n", b"\r\n"))["mean"], -1)

    def test_missing_duplicate_and_unknown_cells(self):
        for data in (TABLE[:-len(TABLE.splitlines(keepends=True)[-1])], TABLE+TABLE.splitlines()[1],
                     TABLE.replace(b"p1", b"p4", 1), TABLE.replace(b",a,", b",c,", 1),
                     TABLE.replace(b",late,", b",extra,", 1), TABLE+b"\n", TABLE.replace(b"pair", b"unit")):
            with self.subTest(data=data[-20:]), self.assertRaises(ValueError):
                sample(table=data)

    def test_rejects_bad_observations(self):
        for raw in (b"true", b"NaN", b"1e1000", b"1e-900", b"4_000", b" 4", b"", b"4,0", b"+inf", b"9007199254740993"):
            with self.subTest(value=raw), self.assertRaises(ValueError):
                sample(table=TABLE.replace(b"early,9", b"early," + raw, 1))

    def test_overflow_in_contrast(self):
        table = TABLE.replace(b"early,9", b"early,1e308").replace(b"early,7", b"early,-1e308")
        with self.assertRaisesRegex(ValueError, "range"):
            sample(table=table)

    def test_draw_count_indices_and_shape(self):
        for d in (b"0,1,2\n", DRAWS+b"0,1,2\n", b"\n"+DRAWS,
                  DRAWS.replace(b"0,0,0", b"0,0", 1), DRAWS.replace(b"0,0,0", b"0,1,2,0", 1)):
            with self.assertRaises(ValueError):
                sample(draws=d)
        for i in (b"00", b"-1", b"3", b"0.0", b"p1", b" "):
            with self.subTest(i=i), self.assertRaises(ValueError):
                sample(draws=i+DRAWS[1:])

    def test_extra_or_duplicate_plan_fields(self):
        with self.assertRaises(ValueError):
            sample(extra="unknown")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            ev.verify(b'{"stage":"pilot",'+PLAN[1:], TABLE, DRAWS)

    def test_rejects_invalid_plan_types_and_ranges(self):
        for cfg in (dict(version=True), dict(stage="final"), dict(metric=""), dict(prefer="neutral"),
                    dict(contrast="unknown"), dict(pairs=["x"]), dict(checkpoints=["early"]),
                    dict(left="b"), dict(right="none"), dict(resamples=2.0), dict(resamples=100001),
                    dict(pairs=["x","x"]), dict(arms=["a", True]), dict(metric={}),
                    dict(draws_sha256="missing"), dict(table_sha256=None)):
            with self.subTest(fields=list(cfg)), self.assertRaises(ValueError):
                sample(**cfg)

    def test_limits_and_failures_do_not_print_input_contents(self):
        with patch.dict(ev.LIMITS, {"draws": 10}):
            with self.assertRaisesRegex(ValueError, "byte limit"):
                ev.verify(PLAN, TABLE, DRAWS)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            names = [root / name for name in ("p", "t", "d")]
            args = list(map(str, names))
            for bad in (None, b'{"secret"', b"\xff", b"{", b"["*3000, b'{"mock": "secret"}'):
                if bad is not None:
                    for f, data in zip(names, (bad, TABLE, DRAWS)):
                        f.write_bytes(data)
                err, out = io.StringIO(), io.StringIO()
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                    self.assertEqual(ev.main(args), 2)
                self.assertEqual(json.loads(err.getvalue())["status"], "rejected")
                self.assertNotIn("secret", err.getvalue())
                self.assertNotIn(d, err.getvalue())
                self.assertEqual(out.getvalue(), "")

    def test_command_accepts_example_without_changing_files(self):
        args = [str(BASE / f) for f in ("plan.json", "metrics.csv", "draws.csv")]
        before = [Path(f).read_bytes() for f in args]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(ev.main(args), 0)
        self.assertEqual(json.loads(out.getvalue())["status"], "checked")
        self.assertEqual(before, [Path(f).read_bytes() for f in args])
