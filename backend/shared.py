import os

import psycopg
from psycopg.rows import dict_row
import redis

STREAM = "checkout:logs:v1"
METRICS_STREAM = "telemetry:metrics:v1"
TRACES_STREAM = "telemetry:traces:v1"
DEPLOYMENTS_STREAM = "telemetry:deployments:v1"
ALL_STREAMS = (STREAM, METRICS_STREAM, TRACES_STREAM, DEPLOYMENTS_STREAM)
GROUP = "persist"
queue = redis.Redis(
    host="redis",
    password=os.environ["REDIS_PASS"],
    decode_responses=True,
    socket_connect_timeout=2,
    socket_timeout=4,
)


def database(role="reader"):
    return psycopg.connect(
        host="db",
        dbname="sre",
        user="sre_" + role,
        password=os.environ["PG_" + role.upper()],
        connect_timeout=2,
        row_factory=dict_row,
    )


def scope(db, item):
    for key in ("org", "project", "service"):
        db.execute("SELECT set_config(%s,%s,true)", ("sre." + key, str(item[key])))
