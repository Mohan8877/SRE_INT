"""Prepare whole HDFS blocks in a private SQLite file, using bounded memory."""

import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from itertools import groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / ".local/hdfs"
ARCHIVE_MD5 = "76a24b4d9a6164d543fb275f89773260"
BLOCK = re.compile(rb"\bblk_(-?\d+)(?=\b|_)")
# Paths, addresses, block identifiers and all remaining decimal values are parameters.
PARAM = re.compile(rb"blk_-?\d+|(?:\d+\.){3}\d+(?::\d+)?|/[\w./:-]+|-?\d+")


@lru_cache(maxsize=4096)
def timestamp(date, clock):
    if len(date) != 6 or len(clock) != 6 or not date.isdigit() or not clock.isdigit():
        raise ValueError("invalid timestamp")
    return int(
        datetime.strptime((date + clock).decode(), "%y%m%d%H%M%S")
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )


def parse(line):
    ids = set(BLOCK.findall(line))
    if len(ids) != 1:
        return "multiple_blocks" if ids else "no_block"
    parts = line.rstrip().split(maxsplit=4)
    if len(parts) != 5:
        return "invalid_header"
    date, clock, _, severity, message = parts
    try:
        ts = timestamp(date, clock)
    except ValueError:
        return "invalid_time"
    text = PARAM.sub(b"<v>", severity + b" " + message).decode()
    return int(ids.pop()), ts, text


def partition(start, end, val_start, test_start):
    if end < val_start:
        return "train"
    if start >= test_start:
        return "test"
    if start >= val_start and end < test_start:
        return "validation"
    return "purged"


def build(db, lines, label_csv):
    labels = {}
    for row in csv.DictReader(label_csv):
        key = row["BlockId"]
        if not BLOCK.fullmatch(key.encode()) or row["Label"] not in (
            "Normal",
            "Anomaly",
        ):
            raise ValueError("invalid label row")
        block = int(key[4:])
        if block in labels:
            raise ValueError("duplicate block label")
        labels[block] = int(row["Label"] == "Anomaly")
    db.executescript("""
      CREATE TABLE event(block INTEGER, ts INTEGER, symbol INTEGER);
      CREATE TABLE message(id INTEGER PRIMARY KEY, text TEXT NOT NULL);
      CREATE TABLE block(id INTEGER PRIMARY KEY, label INTEGER, start INTEGER, end INTEGER,
                         symbols TEXT NOT NULL, part TEXT);
    """)
    stats, symbols, batch = Counter(), {}, []
    for line in lines:
        stats["raw_lines"] += 1
        record = parse(line)
        if isinstance(record, str):
            stats[record] += 1
            continue
        block, ts, text = record
        if block not in labels:
            stats["unlabeled_lines"] += 1
            continue
        batch.append((block, ts, symbols.setdefault(text, len(symbols) + 1)))
        stats["accepted_lines"] += 1
        if len(batch) >= 32768:
            db.executemany("INSERT INTO event VALUES (?,?,?)", batch)
            batch.clear()
    db.executemany("INSERT INTO event VALUES (?,?,?)", batch)
    db.executemany(
        "INSERT INTO message VALUES (?,?)", ((idx, msg) for msg, idx in symbols.items())
    )
    db.execute("CREATE INDEX ordered_events ON event(block,ts)")
    events = db.execute("SELECT block,ts,symbol FROM event ORDER BY block,ts,rowid")

    def blocks():
        for block, group in groupby(events, key=lambda row: row[0]):
            rows = list(group)
            yield (
                block,
                labels.pop(block),
                rows[0][1],
                rows[-1][1],
                ",".join(str(r[2]) for r in rows),
            )

    db.executemany(
        "INSERT INTO block(id,label,start,end,symbols) VALUES (?,?,?,?,?)", blocks()
    )
    stats["labels_without_events"] = len(labels)
    count = db.execute("SELECT count(*) FROM block").fetchone()[0]
    if count < 3:
        raise ValueError("insufficient labeled blocks")

    def boundary(percent):
        return db.execute(
            "SELECT start FROM block ORDER BY start LIMIT 1 OFFSET ?",
            (count * percent // 100,),
        ).fetchone()[0]

    val_start, test_start = boundary(70), boundary(85)
    db.create_function("partition", 4, partition, deterministic=True)
    db.execute(
        "UPDATE block SET part=partition(start,end,?,?)", (val_start, test_start)
    )
    db.execute("CREATE INDEX parts ON block(part,start,id)")
    db.executescript("DROP INDEX ordered_events; DROP TABLE event;")
    return {
        "counts": dict(stats),
        "validation_start": val_start,
        "test_start": test_start,
    }


def prepare():
    os.umask(0o077)
    os.environ["SQLITE_TMPDIR"] = str(ROOT)
    archive = ROOT / "HDFS_v1.zip"
    with archive.open("rb") as f:
        if hashlib.file_digest(f, "md5").hexdigest() != ARCHIVE_MD5:
            raise ValueError("archive differs from Zenodo v8")
    with archive.open("rb") as f:
        archive_hash = hashlib.file_digest(f, "sha256").hexdigest()
    with tempfile.TemporaryDirectory(dir=ROOT) as work:
        target = Path(work) / "blocks.sqlite"
        with zipfile.ZipFile(archive) as z, sqlite3.connect(target) as db:

            def member(basename):
                names = [
                    n
                    for n in z.namelist()
                    if Path(n).name == basename and "__MACOSX" not in n
                ]
                if len(names) != 1:
                    raise ValueError(f"expected one {basename}")
                return names[0]

            log, label = member("HDFS.log"), member("anomaly_label.csv")
            label_bytes = z.read(label)
            db.execute("PRAGMA temp_store=FILE")
            with z.open(log) as raw:
                meta = build(
                    db,
                    io.BufferedReader(raw, 1 << 20),
                    io.StringIO(label_bytes.decode("utf-8-sig")),
                )
            meta.update(
                dataset="LogHub HDFS_v1 / Zenodo 8196385 v8",
                archive_sha256=archive_hash,
                label_sha256=hashlib.sha256(label_bytes).hexdigest(),
                raw_member=log,
                label_member=label,
                raw_crc32=f"{z.getinfo(log).CRC:08x}",
                preparation_sha256=hashlib.sha256(
                    Path(__file__).read_bytes()
                ).hexdigest(),
            )
            db.execute("CREATE TABLE manifest(json TEXT)")
            db.execute(
                "INSERT INTO manifest VALUES (?)", (json.dumps(meta, sort_keys=True),)
            )
            db.commit()
            db.execute("VACUUM")
        db.close()
        target.replace(ROOT / "blocks.sqlite")
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    prepare()
