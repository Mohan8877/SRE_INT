"""Offline HDFS transition baseline. Run train, evaluate and benchmark separately."""

import argparse
import hashlib
import json
import math
import os
import platform
import random
import resource
import sqlite3
import statistics
import sys
import tempfile
import time
from collections import Counter
from importlib.metadata import version
from itertools import pairwise
from pathlib import Path

from drain3.drain import Drain
from ml.prepare import ROOT

VERSION = "hdfs-transition-v1.0.0"
START, END, UNKNOWN = -2, -1, 0
PARSER = {"depth": 4, "sim_th": 0.4, "max_children": 100}


def canonical(data):
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(canonical(data) + b"\n")
    Path(temp.name).replace(path)


def sequences(db, part, normal_only=False):
    query = "SELECT id,label,start,end,symbols FROM block WHERE part=?"
    if normal_only:
        query += " AND label=0"
    for block, label, start, end, symbols in db.execute(
        query + " ORDER BY start,id", (part,)
    ):
        yield block, label, start, end, list(map(int, symbols.split(",")))


def split_summary(db):
    summary = {}
    for part in ("train", "validation", "test", "purged"):
        count, positive, start, end = db.execute(
            "SELECT count(*),sum(label),min(start),max(end) FROM block WHERE part=?",
            (part,),
        ).fetchone()
        digest = hashlib.sha256()
        for (block,) in db.execute(
            "SELECT id FROM block WHERE part=? ORDER BY id", (part,)
        ):
            digest.update(f"{block}\n".encode())
        summary[part] = dict(
            blocks=count,
            anomalies=positive or 0,
            first=start,
            last=end,
            block_ids_sha256=digest.hexdigest(),
        )
    return summary


def parse_token(parser, message):
    cluster = parser.match(message, full_search_strategy="fallback")
    return cluster.cluster_id if cluster else UNKNOWN


class TransitionModel:
    def __init__(self, training_messages, counts):
        self.parser = Drain(**PARSER)
        for message in training_messages:
            self.parser.add_log_message(message)
        self.counts = Counter({(left, right): n for left, right, n in counts})
        self.totals = Counter()
        for (left, _), n in self.counts.items():
            self.totals[left] += n
        self.outcomes = (
            len(self.parser.clusters) + 2
        )  # known templates, UNKNOWN and END
        self.costs = {}

    def score(self, tokens):
        worst = 0.0
        for edge in pairwise([START, *tokens, END]):
            if edge not in self.costs:
                self.costs[edge] = math.log(
                    (self.totals[edge[0]] + self.outcomes) / (self.counts[edge] + 1)
                )
            worst = max(worst, self.costs[edge])
        return worst


def fit(db, messages):
    # The prepared symbol IDs are storage references. Only normal training messages
    # enter Drain3. Fit distinct masked messages in deterministic first-seen order.
    seen = {}
    for _, _, _, _, symbols in sequences(db, "train", normal_only=True):
        for symbol in symbols:
            seen.setdefault(symbol, None)
    text = [messages[s] for s in seen]
    if not text:
        raise ValueError("no normal training events")
    parser = TransitionModel(text, []).parser
    tokens = {s: parse_token(parser, messages[s]) for s in seen}
    counts = Counter()
    for _, _, _, _, symbols in sequences(db, "train", normal_only=True):
        counts.update(pairwise([START, *(tokens[s] for s in symbols), END]))
    return text, [[a, b, n] for (a, b), n in sorted(counts.items())]


def scored(db, part, model, messages):
    cache, groups = {}, {}
    unknown = total = 0
    for _, label, _, _, symbols in sequences(db, part):
        for s in symbols:
            if s not in cache:
                cache[s] = parse_token(model.parser, messages[s])
        tokens = [cache[s] for s in symbols]
        unknown += tokens.count(UNKNOWN)
        total += len(tokens)
        score = model.score(tokens)
        groups.setdefault(score, [0, 0])[label] += 1
    return groups, {"unknown_events": unknown, "events": total}


def curve(groups):
    positives = sum(p for _, p in groups.values())
    negatives = sum(n for n, _ in groups.values())
    if not positives or not negatives:
        raise ValueError("partition requires both classes for evaluation")
    tp = fp = 0
    ap = 0.0
    for threshold, (normal, anomalous) in sorted(groups.items(), reverse=True):
        tp += anomalous
        fp += normal
        precision = tp / (tp + fp)
        ap += anomalous / positives * precision
        yield threshold, tp, fp, positives - tp, negatives - fp, ap


def choose_threshold(groups):
    # Integer cross-products compare F1 exactly. Descending score order breaks
    # equal F1 in favor of fewer false positives, then the higher threshold.
    best, numerator, denominator = None, -1, 1
    for threshold, tp, fp, fn, _, _ in curve(groups):
        num, den = 2 * tp, 2 * tp + fp + fn
        if num * denominator > numerator * den:
            best, numerator, denominator = threshold, num, den
    return best


def metrics(groups, threshold, elapsed_hours):
    points = list(curve(groups))
    positives = sum(p for _, p in groups.values())
    negatives = sum(n for n, _ in groups.values())
    tp = fp = 0
    for score, hit, false, _, _, _ in points:
        if score >= threshold:
            tp, fp = hit, false
    fn = positives - tp
    return dict(
        tp=tp,
        fp=fp,
        fn=fn,
        tn=negatives - fp,
        precision=tp / (tp + fp) if tp + fp else 0.0,
        recall=tp / positives,
        f1=2 * tp / (2 * tp + fp + fn),
        average_precision=points[-1][-1],
        elapsed_hours=elapsed_hours,
        false_alerts_per_elapsed_hour=fp / elapsed_hours if elapsed_hours else None,
    )


def hours(split):
    return (split["last"] - split["first"]) / 3600


def train(db, messages, manifest):
    splits = split_summary(db)
    training, counts = fit(db, messages)
    model = TransitionModel(training, counts)
    groups, coverage = scored(db, "validation", model, messages)
    threshold = choose_threshold(groups)
    return dict(
        version=VERSION,
        dataset=manifest,
        splits=splits,
        smoothing=1,
        parser=PARSER,
        drain3=version("drain3"),
        training_messages=training,
        implementation_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        transitions=counts,
        templates=len(model.parser.clusters),
        threshold=threshold,
        validation=metrics(groups, threshold, hours(splits["validation"])),
        validation_coverage=coverage,
    )


def bootstrap(groups, threshold, replicates=500):
    # Multinomial resampling of whole labeled blocks, aggregated by identical
    # (score, label) pairs. Each draw is equivalent to resampling N block IDs.
    rng = random.Random(2026)
    bins = [
        (score, label, count)
        for score, counts in sorted(groups.items())
        for label, count in enumerate(counts)
        if count
    ]
    total = sum(count for _, _, count in bins)
    samples = {k: [] for k in ("precision", "recall", "f1", "average_precision")}
    for _ in range(replicates):
        remaining = mass = total
        draw = {}
        for score, label, count in bins:
            size = (
                remaining
                if count == mass
                else rng.binomialvariate(remaining, count / mass)
            )
            if size:
                draw.setdefault(score, [0, 0])[label] += size
            remaining -= size
            mass -= count
        if (
            len(
                {
                    label
                    for counts in draw.values()
                    for label, n in enumerate(counts)
                    if n
                }
            )
            < 2
        ):
            continue
        result = metrics(draw, threshold, None)
        for name, values in samples.items():
            values.append(result[name])

    def interval(values):
        if not values:
            return None
        ordered = sorted(values)
        return [ordered[int((len(values) - 1) * q)] for q in (0.025, 0.975)]

    return {name: interval(values) for name, values in samples.items()}


def evaluate(db, messages, artifact):
    model = TransitionModel(artifact["training_messages"], artifact["transitions"])
    groups, coverage = scored(db, "test", model, messages)
    return {
        **metrics(groups, artifact["threshold"], hours(artifact["splits"]["test"])),
        **coverage,
        "block_bootstrap_95pct": bootstrap(groups, artifact["threshold"]),
    }


def benchmark(db, messages, artifact):
    model = TransitionModel(artifact["training_messages"], artifact["transitions"])
    # Uniform reservoir of test blocks, independent of their labels and scores.
    rng, sample = random.Random(2026), []
    for i, (_, _, _, _, symbols) in enumerate(sequences(db, "test")):
        if i < 1024:
            sample.append(symbols)
        else:
            slot = rng.randrange(i + 1)
            if slot < len(sample):
                sample[slot] = symbols

    def infer(symbols):
        return model.score([parse_token(model.parser, messages[s]) for s in symbols])

    for block in sample[:32]:
        infer(block)
    timings = []
    cpu = time.process_time_ns()
    for block in sample:
        start = time.perf_counter_ns()
        infer(block)
        timings.append((time.perf_counter_ns() - start) / 1000)
    cpu_us = (time.process_time_ns() - cpu) / 1000
    ordered = sorted(timings)
    return dict(
        blocks=len(sample),
        events=sum(map(len, sample)),
        batch_size=1,
        p50_us=statistics.median(ordered),
        p95_us=ordered[math.ceil(0.95 * len(ordered)) - 1],
        blocks_per_second=1e6 * len(sample) / sum(timings),
        cpu_us_per_block=cpu_us / len(sample),
        process_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        python=sys.version.split()[0],
        platform=platform.platform(),
    )


def main():
    args = argparse.ArgumentParser()
    args.add_argument("stage", choices=["train", "evaluate", "benchmark"])
    stage = args.parse_args().stage
    os.umask(0o077)
    path = ROOT / "model.json"
    with sqlite3.connect(
        (ROOT / "blocks.sqlite").as_uri() + "?mode=ro", uri=True
    ) as db:
        manifest = json.loads(db.execute("SELECT json FROM manifest").fetchone()[0])
        messages = dict(db.execute("SELECT id,text FROM message"))
        if stage == "train":
            artifact = train(db, messages, manifest)
            write(path, artifact)
            print("Selected validation threshold", artifact["threshold"])
        else:
            artifact = json.loads(path.read_bytes())
            if artifact["dataset"] != manifest or artifact["version"] != VERSION:
                raise ValueError("incompatible dataset or model")
            result = (
                evaluate(db, messages, artifact)
                if stage == "evaluate"
                else benchmark(db, messages, artifact)
            )
            result.update(
                model_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                version=VERSION,
            )
            write(ROOT / (stage + ".json"), result)
            print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
