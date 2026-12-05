"""Synthetic unit and integration fixtures for the offline block baseline."""

import io
import json
import sqlite3
import unittest

from ml.baseline import canonical, choose_threshold, evaluate, metrics, train
from ml.preflight import preflight_report
from ml.prepare import build, parse, partition


def line(block, second, message):
    return f"081109 1200{second:02d} 15 INFO worker: {message} blk_{block}\n".encode()


def fixture():
    lines = []
    labels = ["BlockId,Label"]
    for i in range(40):
        anomalous = i % 4 == 0
        labels.append(f"blk_{i}," + ("Anomaly" if anomalous else "Normal"))
        # Last input line for each block belongs first in its sequence.
        lines.extend(
            [
                line(i, i, "opened"),
                line(i, i, "closed"),
                line(
                    i,
                    max(0, i - 1),
                    "unmapped extra failure detail" if anomalous else "ready",
                ),
            ]
        )
    lines.extend([line(5, 29, "late close"), line(31, 36, "late close")])
    db = sqlite3.connect(":memory:")
    manifest = build(db, iter(lines), io.StringIO("\n".join(labels)))
    return db, manifest


class Preparation(unittest.TestCase):
    def test_identifiers_removed_and_invalid_records_countable(self):
        block, _, text = parse(
            line(-71, 5, "from /192.0.2.1:8080 path /host/private/x")
        )
        self.assertEqual(block, -71)
        for private in ("blk_", "192.0", "8080", "private", "-71"):
            self.assertNotIn(private, text)
        self.assertEqual(parse(line(2, 5, "copy blk_-71")), "multiple_blocks")
        self.assertIsInstance(parse(line(2, 5, "same blk_2")), tuple)
        self.assertEqual(parse(b"orphan message"), "no_block")
        self.assertEqual(parse(line(2, 90, "x")), "invalid_time")

    def test_time_boundaries_and_whole_blocks(self):
        db, manifest = fixture()
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT count(*) FROM block").fetchone()[0], 40)
        for i in (5, 31):
            self.assertEqual(
                db.execute("SELECT part FROM block WHERE id=?", (i,)).fetchone()[0],
                "purged",
            )
        periods = [
            db.execute(
                "SELECT min(start),max(end) FROM block WHERE part=?", (p,)
            ).fetchone()
            for p in ("train", "validation", "test")
        ]
        self.assertLess(periods[0][1], periods[1][0])
        self.assertLess(periods[1][1], periods[2][0])
        ids = [
            set(db.execute("SELECT id FROM block WHERE part=?", (p,)))
            for p in ("train", "validation", "test")
        ]
        self.assertFalse(ids[0] & ids[1] or ids[0] & ids[2] or ids[1] & ids[2])
        self.assertEqual(partition(4, 10, 10, 20), "purged")
        self.assertEqual(partition(10, 10, 10, 20), "validation")
        self.assertEqual(partition(20, 20, 10, 20), "test")
        self.assertEqual(manifest["counts"]["accepted_lines"], 122)
        refs = db.execute("SELECT symbols FROM block WHERE id=1").fetchone()[0]
        messages = dict(db.execute("SELECT id,text FROM message"))
        self.assertEqual(
            [messages[int(k)].split()[2] for k in refs.split(",")],
            ["ready", "opened", "closed"],
        )

    def test_bad_labels_fail_closed(self):
        with sqlite3.connect(":memory:") as db:
            with self.assertRaisesRegex(ValueError, "duplicate"):
                build(db, [], io.StringIO("BlockId,Label\nblk_1,Normal\nblk_1,Anomaly"))


class Evaluation(unittest.TestCase):
    def test_threshold_ties_and_grouped_average_precision(self):
        groups = {2.0: [0, 1], 1.0: [2, 1]}
        self.assertEqual(choose_threshold(groups), 2.0)
        result = metrics(groups, 2.0, 2)
        self.assertEqual([result[k] for k in ("tp", "fp", "tn", "fn")], [1, 0, 2, 1])
        self.assertEqual(result["average_precision"], 0.75)
        self.assertAlmostEqual(result["f1"], 2 / 3)
        self.assertEqual(metrics(groups, 1.0, 2)["false_alerts_per_elapsed_hour"], 1)
        self.assertIsNone(metrics(groups, 1.0, 0)["false_alerts_per_elapsed_hour"])
        with self.assertRaises(ValueError):
            choose_threshold({1: [3, 0]})

    def test_repeatable_fit_and_frozen_holdout(self):
        db, manifest = fixture()
        self.addCleanup(db.close)
        messages = dict(db.execute("SELECT id,text FROM message"))
        model = train(db, messages, manifest)
        encoded = canonical(model)
        self.assertEqual(encoded, canonical(train(db, messages, manifest)))
        self.assertFalse(any("unmapped" in m for m in model["training_messages"]))
        first = evaluate(db, messages, model)
        self.assertGreater(first["unknown_events"], 0)
        self.assertEqual(first, evaluate(db, messages, json.loads(encoded)))
        self.assertEqual(encoded, canonical(model))
        # A previously unseen test message must not alter fitted parameters or threshold.
        db.execute("UPDATE block SET symbols='999' WHERE part='test'")
        messages[999] = "completely novel holdout"
        self.assertEqual(encoded, canonical(train(db, messages, manifest)))

    def test_preflight_report(self):
        db, manifest = fixture()
        self.addCleanup(db.close)
        report = preflight_report(db, manifest)
        self.assertEqual(report["total_blocks"], 40)
        self.assertEqual(report["purged_blocks"], 4)
        self.assertEqual(report["purged_pct"], 10.0)
        self.assertTrue(report["feasible"])
        self.assertEqual(report["lines"]["accepted_lines"], 122)
        self.assertEqual(report["lines"]["excluded_total"], 0)
        self.assertEqual(
            sum(report["splits"][p]["blocks"] for p in ("train", "validation", "test", "purged")),
            40,
        )
        for p in ("train", "validation", "test"):
            self.assertGreater(report["splits"][p]["length_stats"]["max"], 0)

    def test_threshold_comparison_boundary(self):
        from ml.transformer import CausalLogTransformer
        import torch

        threshold = 6.787371943987393
        self.assertEqual(int(threshold >= threshold), 1)
        self.assertEqual(int((threshold - 1e-9) >= threshold), 0)
        self.assertEqual(int((threshold + 1e-9) >= threshold), 1)
        m = CausalLogTransformer(num_tokens=21)
        out = m(torch.zeros((1, 4), dtype=torch.long))
        self.assertEqual(out.shape, (1, 4, 21))


if __name__ == "__main__":
    unittest.main()
