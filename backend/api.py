import hashlib
import json
import os
import re
import secrets
import time
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import UUID
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from google.protobuf.message import DecodeError
from google.rpc.status_pb2 import Status
from itsdangerous import BadSignature, URLSafeTimedSerializer
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import (
    ExportLogsServiceRequest,
    ExportLogsServiceResponse,
)
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
    ExportMetricsServiceRequest,
    ExportMetricsServiceResponse,
)
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
    ExportTraceServiceResponse,
)
from psycopg import OperationalError
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

from .email_delivery import build_reset_url, send_password_reset_email, smtp_configured
from .erasure import purge_org_db, record_erasure, verify_reopen_gate
from .shared import STREAM, database, queue, scope
from .incident_intelligence import build_timeline, rank_root_causes
from .pdf_report import render_report_pdf
from .shared import (
    ALL_STREAMS,
    DEPLOYMENTS_STREAM,
    METRICS_STREAM,
    STREAM,
    TRACES_STREAM,
    database,
    queue,
    scope,
)

@asynccontextmanager
async def lifespan(_app: FastAPI):
    verify_reopen_gate()
    yield


from fastapi.openapi.utils import get_openapi


app = FastAPI(
    title="SRE Intelligence API",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)


def custom_openapi():
    """Attach HTTP Bearer auth schema so Swagger UI exposes the Authorize button."""
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        routes=app.routes,
    )
    schema.setdefault("components", {}).setdefault("securitySchemes", {})["BearerAuth"] = {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
    }
    schema["security"] = [{"BearerAuth": []}]
    app.openapi_schema = schema
    return app.openapi_schema


app.openapi = custom_openapi
signer = URLSafeTimedSerializer(os.environ["SIGNING_KEY"])
hasher = PasswordHasher()
dummy_hash = hasher.hash(secrets.token_hex(16))
media = "application/x-protobuf"
MAX_BYTES = 1024 * 1024
reserved = {"org", "organization", "project", "org_id", "organization_id", "project_id"}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def token(request):
    kind, _, value = request.headers.get("authorization", "").partition(" ")
    if kind.lower() != "bearer" or not value:
        raise HTTPException(401)
    return value


def actor(request):
    try:
        payload = signer.loads(token(request), salt="access", max_age=900)
    except BadSignature:
        raise HTTPException(401)
    if isinstance(payload, dict):
        sub, sid = payload.get("sub"), payload.get("sid")
        if not sub or not sid:
            raise HTTPException(401)
        with database() as db:
            alive = db.execute(
                "SELECT 1 FROM sessions WHERE id=%s AND actor=%s AND expiry>now()",
                (sid, sub),
            ).fetchone()
            if not alive:
                raise HTTPException(401)
        return sub
    return payload


def issue(db, user, response):
    refresh = secrets.token_urlsafe(32)
    sid = uuid4()
    db.execute(
        "INSERT INTO sessions(digest,actor,expiry,id) VALUES (%s,%s,now()+interval '8 hours',%s)",
        (digest(refresh), user, sid),
    )
    response.set_cookie(
        "session",
        refresh,
        secure=True,
        httponly=True,
        samesite="strict",
        path="/api/v1/auth",
        max_age=28800,
    )
    return {"access_token": signer.dumps({"sub": str(user), "sid": str(sid)}, salt="access")}


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=512)


@app.post("/api/v1/auth/login")
def login(data: Login, response: Response):
    with database() as db:
        row = db.execute(
            "SELECT * FROM accounts WHERE email=%s", (data.email.lower(),)
        ).fetchone()
        try:
            hasher.verify(row["password_hash"] if row else dummy_hash, data.password)
        except VerifyMismatchError:
            raise HTTPException(401)
        if not row:
            raise HTTPException(401)
        return issue(db, row["id"], response)


class RegisterOrg(BaseModel):
    organization_name: str = Field(min_length=1, max_length=128)
    email: str = Field(max_length=254)
    password: str = Field(min_length=6, max_length=512)


@app.post("/api/v1/auth/register-org", status_code=201)
def register_org(body: RegisterOrg, response: Response):
    email = body.email.strip().lower()
    org_name = body.organization_name.strip()
    with database() as db:
        if db.execute("SELECT 1 FROM accounts WHERE email=%s", (email,)).fetchone():
            raise HTTPException(409, "Account already exists.")
        org_id, proj_id, actor_id = uuid4(), uuid4(), uuid4()
        db.execute("INSERT INTO organizations(id,name) VALUES (%s,%s)", (org_id, org_name))
        db.execute("INSERT INTO projects(org,id,name) VALUES (%s,%s,%s)", (org_id, proj_id, "Default Project"))
        db.execute("INSERT INTO telemetry_quotas(org,project) VALUES (%s,%s)", (org_id, proj_id))
        db.execute(
            "INSERT INTO accounts(id,email,password_hash) VALUES (%s,%s,%s)",
            (actor_id, email, hasher.hash(body.password)),
        )
        db.execute(
            "INSERT INTO memberships(actor,org,role) VALUES (%s,%s,'org_admin')",
            (actor_id, org_id),
        )
        tok = issue(db, actor_id, response)
        return {
            **tok,
            "org": str(org_id),
            "organization": org_name,
            "project": str(proj_id),
            "email": email,
        }


@app.post("/api/v1/auth/{action}")
def session(action: str, request: Request, response: Response):
    if action not in ("refresh", "logout"):
        raise HTTPException(404)
    if request.headers.get("origin") != os.environ["UI_ORIGIN"]:
        raise HTTPException(403)
    with database() as db:
        row = db.execute(
            "DELETE FROM sessions WHERE digest=%s AND expiry>now() RETURNING actor",
            (digest(request.cookies.get("session", "")),),
        ).fetchone()
        if action == "logout":
            response.delete_cookie("session", path="/api/v1/auth")
            return {"ok": True}
        if not row:
            raise HTTPException(401)
        return issue(db, row["actor"], response)


class PasswordResetRequest(BaseModel):
    email: str = Field(max_length=254)


@app.post("/api/v1/auth/password-reset/request")
def request_password_reset(body: PasswordResetRequest):
    email = body.email.strip().lower()
    with database() as db:
        acct = db.execute("SELECT id FROM accounts WHERE email=%s", (email,)).fetchone()
        if acct:
            raw_token = secrets.token_urlsafe(32)
            db.execute(
                """INSERT INTO password_reset_tokens(digest,actor,expires_at)
                VALUES (%s,%s,now()+interval '15 minutes')""",
                (digest(raw_token), acct["id"]),
            )
            reset_url = build_reset_url(raw_token)
            if os.getenv("RESET_OUTBOX_ENABLED", "0") == "1":
                queue.rpush(
                    "sre:test:reset_outbox",
                    json.dumps({"email": email, "token": raw_token, "url": reset_url}),
                )
            elif smtp_configured():
                send_password_reset_email(email, reset_url)
    return {"ok": True, "message": "If an account exists, a reset link has been delivered."}


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=6, max_length=512)


@app.post("/api/v1/auth/password-reset/confirm")
def confirm_password_reset(body: PasswordResetConfirm):
    with database() as db:
        row = db.execute(
            """UPDATE password_reset_tokens SET used_at=now()
            WHERE digest=%s AND used_at IS NULL AND expires_at>now()
            RETURNING actor""",
            (digest(body.token),),
        ).fetchone()
        if not row:
            raise HTTPException(400, "Invalid, expired, or already used reset token.")
        db.execute(
            "UPDATE accounts SET password_hash=%s WHERE id=%s",
            (hasher.hash(body.new_password), row["actor"]),
        )
        db.execute("DELETE FROM sessions WHERE actor=%s", (row["actor"],))
    return {"ok": True}


@app.post("/api/v1/auth/sessions/revoke-all")
def revoke_all_sessions(request: Request, response: Response):
    user = actor(request)
    with database() as db:
        db.execute("DELETE FROM sessions WHERE actor=%s", (user,))
    response.delete_cookie("session", path="/api/v1/auth")
    return {"ok": True}


VALID_ROLES = {"org_admin", "sre_engineer", "developer", "viewer"}

grants = """SELECT g.org,g.project,p.name AS project_name,g.service,s.name,o.name AS organization,m.role
            FROM grants g
            JOIN services s ON s.id=g.service
            JOIN projects p ON p.org=g.org AND p.id=g.project
            JOIN organizations o ON o.id=g.org
            JOIN memberships m ON m.actor=g.actor AND m.org=g.org
            WHERE g.actor=%s"""


def require_service(db, user: str, service: UUID):
    allowed = db.execute(grants + " AND g.service=%s", (user, service)).fetchone()
    if not allowed:
        raise HTTPException(404)
    scope(db, allowed)
    return allowed


def require_org_role(db, user: str, org: UUID, allowed_roles: set[str]):
    row = db.execute(
        """SELECT m.org, m.role, o.name AS organization
        FROM memberships m JOIN organizations o ON o.id=m.org
        WHERE m.actor=%s AND m.org=%s""",
        (user, org),
    ).fetchone()
    if not row:
        raise HTTPException(404)
    if row["role"] not in allowed_roles:
        raise HTTPException(403, "Insufficient role permissions.")
    return row


def require_project_role(db, user: str, project_id: UUID, allowed_roles: set[str]):
    row = db.execute(
        """SELECT p.org, p.id AS project, p.name AS project_name, m.role, o.name AS organization
        FROM projects p
        JOIN memberships m ON m.org=p.org
        JOIN organizations o ON o.id=p.org
        WHERE m.actor=%s AND p.id=%s""",
        (user, project_id),
    ).fetchone()
    if not row:
        raise HTTPException(404)
    if row["role"] not in allowed_roles:
        raise HTTPException(403, "Insufficient role permissions.")
    return row


def require_service_role(db, user: str, service: UUID, allowed_roles: set[str]):
    allowed = require_service(db, user, service)
    if allowed["role"] not in allowed_roles:
        raise HTTPException(403, "Insufficient role permissions.")
    return allowed


def time_bounds(since: datetime | None, until: datetime | None, col: str = "event_ns"):
    filters, args, bounds = [], [], []
    for instant, op in ((since, ">="), (until, "<")):
        if instant is None:
            bounds.append(None)
            continue
        if instant.tzinfo is None:
            raise HTTPException(400)
        delta = instant - datetime(1970, 1, 1, tzinfo=timezone.utc)
        nanos = (
            delta.days * 86400 + delta.seconds
        ) * 10**9 + delta.microseconds * 1000
        bounds.append(nanos)
        filters.append(col + op + "%s")
        args.append(nanos)
    if all(value is not None for value in bounds) and bounds[0] >= bounds[1]:
        raise HTTPException(400)
    return filters, args, bounds


def paged_query(
    db,
    table: str,
    select_cols: str,
    time_col: str,
    filters: list,
    args: list,
    binding: list,
    cursor: str | None,
    limit: int,
):
    if cursor:
        try:
            identity, nanos, last = signer.loads(cursor, salt="cursor", max_age=900)
            if identity != binding:
                raise ValueError()
        except (BadSignature, ValueError):
            raise HTTPException(400)
        filters.append(f"({time_col},id)<(%s,%s)")
        args.extend([nanos, last])
    rows = db.execute(
        f"SELECT {select_cols} FROM {table} WHERE "
        + " AND ".join(filters)
        + f" ORDER BY {time_col} DESC,id DESC LIMIT %s",
        [*args, limit + 1],
    ).fetchall()
    page = rows[:limit]
    following = None
    if len(rows) > limit:
        following = signer.dumps(
            [binding, int(page[-1][time_col if time_col != "event_ns" else "time_unix_nano"]), page[-1]["id"]],
            salt="cursor",
        )
    return {"items": page, "next_cursor": following}


@app.get("/api/v1/auth/me")
def me(request: Request):
    user = actor(request)
    with database() as db:
        acct = db.execute("SELECT id::text AS actor, email FROM accounts WHERE id=%s", (user,)).fetchone()
        if not acct:
            raise HTTPException(401)
        memberships = db.execute(
            """SELECT m.org::text AS org, o.name AS organization, m.role
            FROM memberships m JOIN organizations o ON o.id=m.org
            WHERE m.actor=%s ORDER BY o.name""",
            (user,),
        ).fetchall()
        projects = db.execute(
            """SELECT p.org::text AS org, o.name AS organization, p.id::text AS project, p.name, m.role
            FROM projects p
            JOIN memberships m ON m.org=p.org
            JOIN organizations o ON o.id=p.org
            WHERE m.actor=%s ORDER BY o.name, p.name""",
            (user,),
        ).fetchall()
        return {"actor": acct["actor"], "email": acct["email"], "memberships": memberships, "projects": projects}


class CreateProject(BaseModel):
    name: str = Field(min_length=1, max_length=128)


@app.delete("/api/v1/orgs/{org_id}")
def delete_organization(org_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        require_org_role(db, user, org_id, {"org_admin"})
        record_erasure(str(org_id), user, status="pending")
        counts = purge_org_db(db, org_id)
    done = record_erasure(str(org_id), user, status="completed")
    return {
        "deleted_org": str(org_id),
        "deleted_rows": sum(counts.values()),
        "erasure_seq": done["seq"],
        "ledger_digest": done["entry_digest"],
    }


@app.post("/api/v1/orgs/{org_id}/projects", status_code=201)
def create_project(org_id: UUID, body: CreateProject, request: Request):
    user = actor(request)
    with database() as db:
        require_org_role(db, user, org_id, {"org_admin"})
        project_id = uuid4()
        db.execute("INSERT INTO projects(org,id,name) VALUES (%s,%s,%s)", (org_id, project_id, body.name.strip()))
        db.execute("INSERT INTO telemetry_quotas(org,project) VALUES (%s,%s)", (org_id, project_id))
        return {"org": str(org_id), "project": str(project_id), "name": body.name.strip()}


@app.get("/api/v1/orgs/{org_id}/members")
def list_members(org_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        require_org_role(db, user, org_id, {"org_admin", "sre_engineer"})
        rows = db.execute(
            """SELECT a.id::text AS actor, a.email, m.role
            FROM memberships m JOIN accounts a ON a.id=m.actor
            WHERE m.org=%s ORDER BY a.email""",
            (org_id,),
        ).fetchall()
        return {"items": rows}


class UpsertMember(BaseModel):
    email: str = Field(max_length=254)
    role: str
    password: str | None = Field(default=None, min_length=6, max_length=512)


@app.post("/api/v1/orgs/{org_id}/members", status_code=201)
def upsert_member(org_id: UUID, body: UpsertMember, request: Request):
    if body.role not in VALID_ROLES:
        raise HTTPException(400, "Invalid role.")
    user = actor(request)
    email = body.email.strip().lower()
    with database() as db:
        require_org_role(db, user, org_id, {"org_admin"})
        acct = db.execute("SELECT id FROM accounts WHERE email=%s", (email,)).fetchone()
        if not acct:
            if not body.password:
                raise HTTPException(400, "Password required for new account.")
            acct_id = uuid4()
            db.execute(
                "INSERT INTO accounts(id,email,password_hash) VALUES (%s,%s,%s)",
                (acct_id, email, hasher.hash(body.password)),
            )
        else:
            acct_id = acct["id"]
        db.execute(
            """INSERT INTO memberships(actor,org,role) VALUES (%s,%s,%s)
            ON CONFLICT (actor,org) DO UPDATE SET role=EXCLUDED.role""",
            (acct_id, org_id, body.role),
        )
        return {"actor": str(acct_id), "org": str(org_id), "email": email, "role": body.role}


class GrantService(BaseModel):
    email: str = Field(max_length=254)
    service: UUID


@app.post("/api/v1/projects/{project_id}/grants", status_code=201)
def add_grant(project_id: UUID, body: GrantService, request: Request):
    user = actor(request)
    email = body.email.strip().lower()
    with database() as db:
        proj = require_project_role(db, user, project_id, {"org_admin"})
        member = db.execute(
            """SELECT a.id FROM accounts a
            JOIN memberships m ON m.actor=a.id
            WHERE a.email=%s AND m.org=%s""",
            (email, proj["org"]),
        ).fetchone()
        if not member:
            raise HTTPException(404, "Member not found in organization.")
        svc = db.execute(
            "SELECT id FROM services WHERE org=%s AND project=%s AND id=%s",
            (proj["org"], project_id, body.service),
        ).fetchone()
        if not svc:
            raise HTTPException(404, "Service not found in project.")
        db.execute(
            "INSERT INTO grants(actor,org,project,service) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (member["id"], proj["org"], project_id, body.service),
        )
        return {"actor": str(member["id"]), "email": email, "project": str(project_id), "service": str(body.service)}


@app.delete("/api/v1/projects/{project_id}/grants/{actor_id}/{service_id}")
def remove_grant(project_id: UUID, actor_id: UUID, service_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        proj = require_project_role(db, user, project_id, {"org_admin"})
        db.execute(
            "DELETE FROM grants WHERE actor=%s AND org=%s AND project=%s AND service=%s",
            (actor_id, proj["org"], project_id, service_id),
        )
        return {"ok": True}


@app.get("/api/v1/projects/{project_id}/settings")
def get_project_settings(project_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        proj = require_project_role(db, user, project_id, VALID_ROLES)
        quota = db.execute(
            "SELECT max_events_per_minute, max_queue_depth FROM telemetry_quotas WHERE org=%s AND project=%s",
            (proj["org"], project_id),
        ).fetchone() or {"max_events_per_minute": 6000, "max_queue_depth": 10000}
        if proj["role"] in ("org_admin", "sre_engineer"):
            svc_rows = db.execute(
                "SELECT id::text AS service, name FROM services WHERE org=%s AND project=%s ORDER BY name",
                (proj["org"], project_id),
            ).fetchall()
        else:
            svc_rows = db.execute(
                """SELECT s.id::text AS service, s.name FROM services s
                JOIN grants g ON g.org=s.org AND g.project=s.project AND g.service=s.id
                WHERE g.actor=%s AND s.org=%s AND s.project=%s ORDER BY s.name""",
                (user, proj["org"], project_id),
            ).fetchall()
        svc_ids = [r["service"] for r in svc_rows]
        integrations = (
            db.execute(
                """SELECT i.id::text AS integration, i.service::text AS service, s.name AS service_name,
                i.environment::text AS environment,
                (SELECT count(*) FROM keys k WHERE k.integration=i.id AND NOT k.revoked AND k.expires_at>now()) AS active_keys
                FROM integrations i JOIN services s ON s.id=i.service
                WHERE i.org=%s AND i.project=%s AND i.service = ANY(%s::uuid[])
                ORDER BY s.name, i.id""",
                (proj["org"], project_id, svc_ids),
            ).fetchall()
            if svc_ids
            else []
        )
        return {
            "org": str(proj["org"]),
            "organization": proj["organization"],
            "project": str(proj["project"]),
            "name": proj["project_name"],
            "role": proj["role"],
            "max_events_per_minute": quota["max_events_per_minute"],
            "max_queue_depth": quota["max_queue_depth"],
            "services": svc_rows,
            "integrations": integrations,
        }


class ProjectSettingsUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    max_events_per_minute: int = Field(ge=1, le=1000000)
    max_queue_depth: int = Field(ge=10, le=100000)


@app.put("/api/v1/projects/{project_id}/settings")
def update_project_settings(project_id: UUID, body: ProjectSettingsUpdate, request: Request):
    user = actor(request)
    with database() as db:
        proj = require_project_role(db, user, project_id, {"org_admin"})
        db.execute(
            "UPDATE projects SET name=%s WHERE org=%s AND id=%s",
            (body.name.strip(), proj["org"], project_id),
        )
        db.execute(
            """INSERT INTO telemetry_quotas(org,project,max_events_per_minute,max_queue_depth)
            VALUES (%s,%s,%s,%s)
            ON CONFLICT (org,project) DO UPDATE
            SET max_events_per_minute=EXCLUDED.max_events_per_minute,
                max_queue_depth=EXCLUDED.max_queue_depth""",
            (proj["org"], project_id, body.max_events_per_minute, body.max_queue_depth),
        )
        return {
            "project": str(project_id),
            "name": body.name.strip(),
            "max_events_per_minute": body.max_events_per_minute,
            "max_queue_depth": body.max_queue_depth,
        }


@app.post("/api/v1/integrations/{integration_id}/rotate")
def rotate_integration_key(integration_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        row = db.execute("SELECT service FROM integrations WHERE id=%s", (integration_id,)).fetchone()
        if not row:
            raise HTTPException(404)
        require_service_role(db, user, row["service"], {"org_admin", "sre_engineer"})
        db.execute("UPDATE keys SET revoked=true WHERE integration=%s AND NOT revoked", (integration_id,))
        raw_key = "sre_" + secrets.token_urlsafe(32)
        db.execute("INSERT INTO keys(digest,integration) VALUES (%s,%s)", (digest(raw_key), integration_id))
        return {"integration": str(integration_id), "api_key": raw_key}


@app.post("/api/v1/integrations/{integration_id}/revoke")
def revoke_integration_key(integration_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        row = db.execute("SELECT service FROM integrations WHERE id=%s", (integration_id,)).fetchone()
        if not row:
            raise HTTPException(404)
        require_service_role(db, user, row["service"], {"org_admin", "sre_engineer"})
        db.execute("UPDATE keys SET revoked=true WHERE integration=%s AND NOT revoked", (integration_id,))
        return {"integration": str(integration_id), "revoked": True}


@app.get("/api/v1/services")
def services(request: Request):
    with database() as db:
        return {"items": db.execute(grants, (actor(request),)).fetchall()}


@app.get("/api/v1/projects/{project_id}/services")
def project_services(project_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        rows = db.execute(
            grants + " AND g.project=%s", (user, project_id)
        ).fetchall()
        if not rows:
            member = db.execute(
                """SELECT 1 FROM memberships m JOIN projects p ON p.org=m.org
                WHERE m.actor=%s AND p.id=%s""",
                (user, project_id),
            ).fetchone()
            if not member:
                raise HTTPException(404)
        return {"items": rows}


class RegisterService(BaseModel):
    name: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9._-]+$")


@app.post("/api/v1/projects/{project_id}/services", status_code=201)
def register_service(project_id: UUID, body: RegisterService, request: Request):
    user = actor(request)
    with database() as db:
        proj = require_project_role(db, user, project_id, {"org_admin", "sre_engineer"})
        existing = db.execute(
            "SELECT id FROM services WHERE org=%s AND project=%s AND name=%s",
            (proj["org"], proj["project"], body.name),
        ).fetchone()
        if existing:
            raise HTTPException(409)
        service_id = uuid4()
        db.execute(
            "INSERT INTO services(org,project,id,name) VALUES (%s,%s,%s,%s)",
            (proj["org"], proj["project"], service_id, body.name),
        )
        db.execute(
            "INSERT INTO grants(actor,org,project,service) VALUES (%s,%s,%s,%s)",
            (user, proj["org"], proj["project"], service_id),
        )
        return {
            "service": str(service_id),
            "name": body.name,
            "project": str(proj["project"]),
            "org": str(proj["org"]),
        }


@app.post("/api/v1/services/{service}/integrations", status_code=201)
def register_integration(service: UUID, request: Request):
    user = actor(request)
    with database() as db:
        allowed = require_service_role(db, user, service, {"org_admin", "sre_engineer"})
        integration_id = uuid4()
        environment_id = uuid4()
        raw_key = "sre_" + secrets.token_urlsafe(32)
        db.execute(
            "INSERT INTO integrations(id,org,project,service,environment) VALUES (%s,%s,%s,%s,%s)",
            (
                integration_id,
                allowed["org"],
                allowed["project"],
                service,
                environment_id,
            ),
        )
        db.execute(
            "INSERT INTO keys(digest,integration) VALUES (%s,%s)",
            (digest(raw_key), integration_id),
        )
        return {
            "integration": str(integration_id),
            "service": str(service),
            "environment": str(environment_id),
            "api_key": raw_key,
        }


class QuotaUpdate(BaseModel):
    max_events_per_minute: int = Field(ge=1, le=1000000)
    max_queue_depth: int = Field(ge=10, le=100000)


@app.put("/api/v1/projects/{project_id}/quota")
def update_quota(project_id: UUID, body: QuotaUpdate, request: Request):
    user = actor(request)
    with database() as db:
        proj = require_project_role(db, user, project_id, {"org_admin"})
        db.execute(
            """INSERT INTO telemetry_quotas(org,project,max_events_per_minute,max_queue_depth)
            VALUES (%s,%s,%s,%s)
            ON CONFLICT (org,project) DO UPDATE
            SET max_events_per_minute=EXCLUDED.max_events_per_minute,
                max_queue_depth=EXCLUDED.max_queue_depth""",
            (proj["org"], proj["project"], body.max_events_per_minute, body.max_queue_depth),
        )
        return {
            "project": str(proj["project"]),
            "max_events_per_minute": body.max_events_per_minute,
            "max_queue_depth": body.max_queue_depth,
        }


@app.get("/api/v1/services/{service}/logs")
def logs(
    service: UUID,
    request: Request,
    event_id: UUID | None = None,
    trace_id: str | None = None,
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
    since: datetime | None = Query(None, alias="from"),
    until: datetime | None = Query(None, alias="to"),
):
    user = actor(request)
    with database() as db:
        allowed = db.execute(grants + " AND g.service=%s", (user, service)).fetchone()
        if not allowed:
            raise HTTPException(404)
        scope(db, allowed)
        filters = ["service=%s"]
        args = [service]
        bounds = []
        for instant, op in ((since, ">="), (until, "<")):
            if instant is None:
                bounds.append(None)
                continue
            if instant.tzinfo is None:
                raise HTTPException(400)
            delta = instant - datetime(1970, 1, 1, tzinfo=timezone.utc)
            nanos = (
                delta.days * 86400 + delta.seconds
            ) * 10**9 + delta.microseconds * 1000
            bounds.append(nanos)
            filters.append("event_ns" + op + "%s")
            args.append(nanos)
        if all(value is not None for value in bounds) and bounds[0] >= bounds[1]:
            raise HTTPException(400)
        require_service(db, user, service)
        tfilters, args, bounds = time_bounds(since, until, "event_ns")
        filters = ["service=%s", *tfilters]
        args = [service, *args]
        binding = [user, str(service), str(event_id), *bounds]
        if trace_id is not None:
            binding.append(trace_id)
            filters.append("trace_id=%s")
            args.append(trace_id.lower())
        if event_id:
            filters.append("source_event_id=%s")
            args.append(event_id)
        if cursor:
            try:
                identity, nanos, last = signer.loads(cursor, salt="cursor", max_age=900)
                if identity != binding:
                    raise ValueError()
            except (BadSignature, ValueError):
                raise HTTPException(400)
            filters.append("(event_ns,id)<(%s,%s)")
            args.extend([nanos, last])
        return paged_query(
            db,
            "log_events",
            "id,source_event_id,event_ns::text AS time_unix_nano,body,severity,trace_id",
            "event_ns",
            filters,
            args,
            binding,
            cursor,
            limit,
        )


@app.get("/api/v1/services/{service}/metrics")
def query_metrics(
    service: UUID,
    request: Request,
    metric_name: str | None = None,
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
    since: datetime | None = Query(None, alias="from"),
    until: datetime | None = Query(None, alias="to"),
):
    user = actor(request)
    with database() as db:
        require_service(db, user, service)
        tfilters, args, bounds = time_bounds(since, until, "event_ns")
        filters = ["service=%s", *tfilters]
        args = [service, *args]
        binding = ["metrics", user, str(service), str(metric_name), *bounds]
        if metric_name:
            filters.append("metric_name=%s")
            args.append(metric_name)
        return paged_query(
            db,
            "metric_samples",
            "id,source_event_id,event_ns::text AS time_unix_nano,metric_name,metric_type,unit,value_double AS value,attributes",
            "event_ns",
            filters,
            args,
            binding,
            cursor,
            limit,
        )


@app.get("/api/v1/services/{service}/traces")
def query_traces(
    service: UUID,
    request: Request,
    trace_id: str | None = None,
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
    since: datetime | None = Query(None, alias="from"),
    until: datetime | None = Query(None, alias="to"),
):
    user = actor(request)
    with database() as db:
        require_service(db, user, service)
        tfilters, args, bounds = time_bounds(since, until, "start_ns")
        filters = ["service=%s", *tfilters]
        args = [service, *args]
        binding = ["traces", user, str(service), str(trace_id), *bounds]
        if trace_id:
            filters.append("trace_id=%s")
            args.append(trace_id.lower())
        return paged_query(
            db,
            "spans",
            "id,source_event_id,trace_id,span_id,parent_span_id,name,kind,status_code,start_ns::text AS start_ns,end_ns::text AS end_ns,duration_ns::text AS duration_ns,attributes",
            "start_ns",
            filters,
            args,
            binding,
            cursor,
            limit,
        )


@app.get("/api/v1/services/{service}/traces/{trace_id}")
def trace_detail(service: UUID, trace_id: str, request: Request):
    user = actor(request)
    tid = trace_id.lower()
    with database() as db:
        require_service(db, user, service)
        spans = db.execute(
            """SELECT id,source_event_id,trace_id,span_id,parent_span_id,name,kind,status_code,
            start_ns::text AS start_ns,end_ns::text AS end_ns,duration_ns::text AS duration_ns,attributes
            FROM spans WHERE service=%s AND trace_id=%s ORDER BY start_ns ASC,id ASC LIMIT 200""",
            (service, tid),
        ).fetchall()
        linked_logs = db.execute(
            """SELECT id,source_event_id,event_ns::text AS time_unix_nano,body,severity,trace_id
            FROM log_events WHERE service=%s AND trace_id=%s ORDER BY event_ns ASC,id ASC LIMIT 200""",
            (service, tid),
        ).fetchall()
        return {"trace_id": tid, "spans": spans, "logs": linked_logs}


@app.get("/api/v1/services/{service}/deployments")
def query_deployments(
    service: UUID,
    request: Request,
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
    since: datetime | None = Query(None, alias="from"),
    until: datetime | None = Query(None, alias="to"),
):
    user = actor(request)
    with database() as db:
        require_service(db, user, service)
        tfilters, args, bounds = time_bounds(since, until, "event_ns")
        filters = ["service=%s", *tfilters]
        args = [service, *args]
        binding = ["deployments", user, str(service), *bounds]
        return paged_query(
            db,
            "deployment_events",
            "id,source_event_id,event_ns::text AS time_unix_nano,version,environment_name,commit_sha,deployed_by,metadata",
            "event_ns",
            filters,
            args,
            binding,
            cursor,
            limit,
        )


@app.get("/api/v1/services/{service}/dependencies")
def service_dependencies(service: UUID, request: Request):
    user = actor(request)
    with database() as db:
        require_service(db, user, service)
        rows = db.execute(
            """SELECT d.source_service, s1.name AS source_name,
            d.target_service, s2.name AS target_name,
            d.call_count, d.last_seen_at
            FROM service_dependencies d
            JOIN services s1 ON s1.id=d.source_service
            JOIN services s2 ON s2.id=d.target_service
            WHERE d.source_service=%s OR d.target_service=%s
            ORDER BY d.call_count DESC""",
            (service, service),
        ).fetchall()
        return {"items": rows}


@app.get("/api/v1/services/{service}/health")
def service_health(service: UUID, request: Request):
    user = actor(request)
    with database() as db:
        allowed = require_service(db, user, service)
        cutoff_ns = time.time_ns() - 900 * 10**9
        log_stats = db.execute(
            """SELECT count(*) AS total,
            count(*) FILTER (WHERE severity='ERROR') AS errors
            FROM log_events WHERE service=%s AND event_ns>=%s""",
            (service, cutoff_ns),
        ).fetchone()
        metric_stats = db.execute(
            "SELECT count(*) AS total FROM metric_samples WHERE service=%s AND event_ns>=%s",
            (service, cutoff_ns),
        ).fetchone()
        span_stats = db.execute(
            """SELECT count(*) AS total,
            count(*) FILTER (WHERE status_code='ERROR') AS errors
            FROM spans WHERE service=%s AND start_ns>=%s""",
            (service, cutoff_ns),
        ).fetchone()
        dep_stats = db.execute(
            "SELECT count(*) AS total FROM deployment_events WHERE service=%s AND event_ns>=%s",
            (service, cutoff_ns),
        ).fetchone()
        heartbeats = db.execute(
            """SELECT integration, last_seen_at, last_signal_type, events_accepted,
            (extract(epoch FROM (now() - last_seen_at)) <= 120) AS connected
            FROM integration_heartbeats WHERE service=%s ORDER BY last_seen_at DESC""",
            (service,),
        ).fetchall()
        quota = db.execute(
            "SELECT max_events_per_minute, max_queue_depth FROM telemetry_quotas WHERE org=%s AND project=%s",
            (allowed["org"], allowed["project"]),
        ).fetchone() or {"max_events_per_minute": 6000, "max_queue_depth": 10000}

    bucket = int(time.time() // 60)
    current_minute = int(queue.get(f"quota:{allowed['project']}:{bucket}") or 0)
    backlog = {
        "logs": queue.xlen(STREAM),
        "metrics": queue.xlen(METRICS_STREAM),
        "traces": queue.xlen(TRACES_STREAM),
        "deployments": queue.xlen(DEPLOYMENTS_STREAM),
    }
    connected = any(h["connected"] for h in heartbeats)
    if not heartbeats or not connected:
        status = "disconnected"
    elif (log_stats["errors"] or 0) > 0 or (span_stats["errors"] or 0) > 0:
        status = "degraded"
    else:
        status = "healthy"
    return {
        "service": str(service),
        "name": allowed["name"],
        "organization": allowed["organization"],
        "status": status,
        "integrations": heartbeats,
        "counts": {
            "logs": log_stats["total"],
            "error_logs": log_stats["errors"],
            "metrics": metric_stats["total"],
            "spans": span_stats["total"],
            "error_spans": span_stats["errors"],
            "deployments": dep_stats["total"],
        },
        "quota": {
            "max_events_per_minute": quota["max_events_per_minute"],
            "current_minute_events": current_minute,
            "max_queue_depth": quota["max_queue_depth"],
        },
        "backlog": backlog,
    }


def _parse_external_log(body: str) -> dict | None:
    """Parse JSON external provider logs (e.g. github_status)."""
    if not body:
        return None
    try:
        payload = json.loads(body)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    src = str(payload.get("source") or "")
    if src.startswith("github_status"):
        return payload
    return None


@app.get("/api/v1/services/{service}/external")
def service_external(service: UUID, request: Request):
    user = actor(request)
    with database() as db:
        allowed = require_service(db, user, service)
        scope(db, allowed)
        log_rows = db.execute(
            """SELECT event_ns, body, severity
            FROM log_events
            WHERE service=%s
            ORDER BY event_ns DESC, id DESC
            LIMIT 1500""",
            (service,),
        ).fetchall()
        heartbeats = db.execute(
            """SELECT integration::text AS integration, last_seen_at, last_signal_type, events_accepted,
            (extract(epoch FROM (now() - last_seen_at)) <= 120) AS connected
            FROM integration_heartbeats WHERE service=%s ORDER BY last_seen_at DESC""",
            (service,),
        ).fetchall()

    now_ns = time.time_ns()
    one_min_ago_ns = now_ns - 60 * 1_000_000_000
    fifteen_min_ago_ns = now_ns - 15 * 60 * 1_000_000_000

    total_events = 0
    events_last_min = 0
    type_counts: Counter[str] = Counter()
    domain_counts: Counter[str] = Counter()
    minute_counts: Counter[str] = Counter()
    github_health = None
    incidents_by_id: dict[str, dict] = {}

    for row in log_rows:
        payload = _parse_external_log(str(row["body"] or ""))
        if not payload:
            continue
        src = str(payload.get("source") or "")

        total_events += 1
        ns = int(row["event_ns"])
        if ns >= one_min_ago_ns:
            events_last_min += 1
        if ns >= fifteen_min_ago_ns:
            bucket_dt = datetime.fromtimestamp((ns // 1_000_000_000 // 60) * 60, tz=timezone.utc)
            minute_counts[bucket_dt.strftime("%H:%M")] += 1

        if src == "github_status_summary":
            type_counts["github_summary"] += 1
            if github_health is None:
                github_health = {
                    "provider": "github",
                    "indicator": payload.get("indicator", "unknown"),
                    "description": payload.get("description", ""),
                    "updated_at": payload.get("updated_at"),
                    "components": payload.get("components") or [],
                }
        elif src == "github_status_incident":
            type_counts["github_incident"] += 1
            inc_id = str(payload.get("incident_id") or "")
            if inc_id and inc_id not in incidents_by_id:
                incidents_by_id[inc_id] = {
                    "incident_id": inc_id,
                    "provider": str(payload.get("provider") or "github"),
                    "origin": "external_provider",
                    "name": str(payload.get("name") or "GitHub Status Incident"),
                    "status": str(payload.get("status") or "unknown"),
                    "impact": str(payload.get("impact") or "minor"),
                    "created_at": payload.get("created_at"),
                    "updated_at": payload.get("updated_at"),
                    "resolved_at": payload.get("resolved_at"),
                    "update_body": str(payload.get("update_body") or ""),
                }

    latest_hb = heartbeats[0] if heartbeats else None
    if not latest_hb:
        sync_status = "disconnected"
    elif latest_hb["connected"]:
        sync_status = "connected"
    else:
        sync_status = "stale"

    return {
        "service": str(service),
        "name": allowed["name"],
        "organization": allowed["organization"],
        "total_events": total_events,
        "events_per_minute": events_last_min,
        "by_type": [{"type": k, "count": v} for k, v in type_counts.most_common(10)],
        "by_domain": [{"domain": k, "count": v} for k, v in domain_counts.most_common(10)],
        "activity_trend": [
            {"bucket_utc": k, "count": minute_counts[k]} for k in sorted(minute_counts.keys())
        ],
        "github_health": github_health,
        "external_incidents": list(incidents_by_id.values())[:20],
        "sync": {
            "status": sync_status,
            "last_seen_at": (
                latest_hb["last_seen_at"].isoformat()
                if latest_hb and hasattr(latest_hb["last_seen_at"], "isoformat")
                else (str(latest_hb["last_seen_at"]) if latest_hb else None)
            ),
            "events_accepted": latest_hb["events_accepted"] if latest_hb else 0,
            "last_signal_type": latest_hb["last_signal_type"] if latest_hb else None,
        },
        "ml_compatibility": {
            "status": "unscored_unsupported",
            "message": "HDFS Transformer and orders-api Isolation Forest/GRU are not applied to external telemetry.",
        },
    }


@app.get("/api/v1/models")
def list_models(request: Request):
    actor(request)
    with database() as db:
        rows = db.execute(
            """SELECT r.id, r.name, r.task, r.description, r.created_at,
            v.id AS latest_version_id, v.version AS latest_version,
            v.status AS latest_status, v.scoring_method, v.threshold, v.comparison,
            v.artifact_sha256, v.bundle_sha256, v.report_sha256, v.metrics, v.provenance
            FROM model_registry r
            LEFT JOIN LATERAL (
                SELECT * FROM model_versions mv WHERE mv.registry_id=r.id
                ORDER BY mv.created_at DESC LIMIT 1
            ) v ON true
            ORDER BY r.created_at DESC"""
        ).fetchall()
        return {"items": rows}


@app.get("/api/v1/models/{model_id}/versions")
def list_model_versions(model_id: UUID, request: Request):
    actor(request)
    with database() as db:
        reg = db.execute("SELECT id FROM model_registry WHERE id=%s", (model_id,)).fetchone()
        if not reg:
            raise HTTPException(404)
        rows = db.execute(
            """SELECT id, registry_id, model_name, version, artifact_uri,
            artifact_sha256, bundle_sha256, report_sha256, framework,
            scoring_method, threshold, comparison, metrics, provenance, status, created_at
            FROM model_versions WHERE registry_id=%s ORDER BY created_at DESC""",
            (model_id,),
        ).fetchall()
        return {"items": rows}


@app.get("/api/v1/intelligence/anomalies")
def list_log_anomalies(
    request: Request,
    service: UUID | None = None,
    scoring_status: str | None = None,
    predicted_anomaly: bool | None = None,
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
):
    user = actor(request)
    with database() as db:
        if service is not None:
            granted = [require_service(db, user, service)]
        else:
            granted = db.execute(grants, (user,)).fetchall()
        if not granted:
            return {"items": [], "next_cursor": None}

        binding = ["anomalies", user, str(service), str(scoring_status), str(predicted_anomaly)]
        cursor_bound = None
        if cursor:
            try:
                identity, nanos, last = signer.loads(cursor, salt="cursor", max_age=900)
                if identity != binding:
                    raise ValueError()
                cursor_bound = (nanos, last)
            except (BadSignature, ValueError):
                raise HTTPException(400)

        all_rows = []
        for g in granted:
            scope(db, g)
            filters = ["a.service=%s"]
            args = [g["service"]]
            if scoring_status is not None:
                filters.append("a.scoring_status=%s")
                args.append(scoring_status)
            if predicted_anomaly is not None:
                filters.append("a.predicted_anomaly=%s")
                args.append(predicted_anomaly)
            if cursor_bound is not None:
                filters.append("(a.event_ns,a.id)<(%s,%s)")
                args.extend(cursor_bound)
            rows = db.execute(
                """SELECT a.id, a.service, a.sequence_key, a.source_event_id,
                a.event_ns::text AS time_unix_nano, a.model_version_id,
                mv.model_name, mv.version, a.event_count, a.unknown_count,
                a.template_coverage, a.anomaly_score, a.threshold,
                a.predicted_anomaly, a.scoring_status, a.shadow_mode,
                a.evidence, a.scored_at
                FROM log_anomaly_scores a
                JOIN model_versions mv ON mv.id=a.model_version_id
                WHERE """
                + " AND ".join(filters)
                + " ORDER BY a.event_ns DESC, a.id DESC LIMIT %s",
                [*args, limit + 1],
            ).fetchall()
            all_rows.extend(rows)

        all_rows.sort(key=lambda r: (int(r["time_unix_nano"]), r["id"]), reverse=True)
        page = all_rows[:limit]
        following = None
        if len(all_rows) > limit:
            following = signer.dumps(
                [binding, int(page[-1]["time_unix_nano"]), page[-1]["id"]],
                salt="cursor",
            )
        return {"items": page, "next_cursor": following}


@app.get("/api/v1/intelligence/metric-anomalies")
def list_metric_anomalies(
    request: Request,
    service: UUID | None = None,
    predicted_anomaly: bool | None = None,
    limit: int = Query(50, ge=1, le=100),
):
    user = actor(request)
    with database() as db:
        granted = [require_service(db, user, service)] if service else db.execute(grants, (user,)).fetchall()
        all_rows = []
        for g in granted:
            scope(db, g)
            filters = ["m.service=%s"]
            args = [g["service"]]
            if predicted_anomaly is not None:
                filters.append("m.predicted_anomaly=%s")
                args.append(predicted_anomaly)
            rows = db.execute(
                """SELECT m.id, m.service, m.event_ns::text AS time_unix_nano,
                m.model_version_id, mv.model_name, mv.version,
                m.request_count, m.latency_mean_ms, m.latency_p95_ms,
                m.anomaly_score, m.threshold, m.predicted_anomaly,
                m.shadow_mode, m.source_metric_ids, m.scored_at
                FROM metric_anomaly_scores m
                JOIN model_versions mv ON mv.id=m.model_version_id
                WHERE """
                + " AND ".join(filters)
                + " ORDER BY m.event_ns DESC, m.id DESC LIMIT %s",
                [*args, limit],
            ).fetchall()
            all_rows.extend(rows)
        all_rows.sort(key=lambda r: (int(r["time_unix_nano"]), r["id"]), reverse=True)
        return {"items": all_rows[:limit]}


@app.get("/api/v1/services/{service}/forecasts")
def list_service_forecasts(
    service: UUID,
    request: Request,
    environment: UUID | None = None,
    limit: int = Query(50, ge=1, le=100),
):
    user = actor(request)
    with database() as db:
        g = require_service(db, user, service)
        scope(db, g)
        filters = ["f.service=%s"]
        args: list = [g["service"]]
        if environment is not None:
            filters.append("f.environment=%s")
            args.append(environment)
        items = db.execute(
            """SELECT f.id, f.service::text AS service, f.environment::text AS environment,
            f.model_version_id::text AS model_version_id, f.artifact_version,
            f.last_input_bucket_ns::text AS last_input_bucket_ns,
            f.target_bucket_ns::text AS target_bucket_ns,
            f.issued_at, f.status,
            f.forecast_latency_mean_ms, f.pi90_lower_ms, f.pi90_upper_ms,
            f.forecast_request_count, f.actual_latency_mean_ms, f.actual_request_count,
            f.observed_at, f.source_bucket_ns
            FROM metric_forecasts f
            WHERE """
            + " AND ".join(filters)
            + " ORDER BY f.target_bucket_ns DESC, f.id DESC LIMIT %s",
            [*args, limit],
        ).fetchall()

        env_rows = (
            [{"environment": str(environment)}]
            if environment is not None
            else db.execute(
                "SELECT DISTINCT environment::text AS environment FROM metric_anomaly_scores WHERE service=%s AND environment IS NOT NULL ORDER BY environment",
                (g["service"],),
            ).fetchall()
        )
        readiness = []
        bucket_ns = 2_000_000_000
        for er in env_rows:
            env_id = er["environment"]
            recent = db.execute(
                """SELECT event_ns FROM metric_anomaly_scores
                WHERE service=%s AND environment=%s
                ORDER BY event_ns DESC LIMIT 5""",
                (g["service"], env_id),
            ).fetchall()
            if not recent:
                readiness.append({
                    "environment": env_id,
                    "state": "no_data",
                    "consecutive_buckets": 0,
                    "required_buckets": 5,
                    "last_bucket_ns": None,
                    "message": "No complete 2s metric buckets recorded yet (warm-up requires 5 consecutive buckets).",
                })
                continue
            consecutive = 1
            for i in range(len(recent) - 1):
                if int(recent[i]["event_ns"]) - int(recent[i + 1]["event_ns"]) == bucket_ns:
                    consecutive += 1
                else:
                    break
            if consecutive >= 5:
                state = "ready"
                msg = "Ready: 5/5 consecutive 2s buckets available."
            elif len(recent) > consecutive:
                state = "gap_detected"
                msg = f"Missing data / gap detected: {consecutive}/5 consecutive 2s buckets since last gap."
            else:
                state = "warming_up"
                msg = f"Warm-up: {consecutive}/5 consecutive 2s buckets collected."
            readiness.append({
                "environment": env_id,
                "state": state,
                "consecutive_buckets": consecutive,
                "required_buckets": 5,
                "last_bucket_ns": str(recent[0]["event_ns"]),
                "message": msg,
            })
        return {"items": items, "readiness": readiness}


def _find_incident(db, user: str, incident_id: UUID):
    granted = db.execute(grants, (user,)).fetchall()
    for g in granted:
        scope(db, g)
        row = db.execute("SELECT * FROM incidents WHERE id=%s", (incident_id,)).fetchone()
        if row:
            return row
    raise HTTPException(404)


@app.get("/api/v1/incidents")
def list_incidents(
    request: Request,
    service: UUID | None = None,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=100),
):
    user = actor(request)
    with database() as db:
        granted = [require_service(db, user, service)] if service else db.execute(grants, (user,)).fetchall()
        all_rows = []
        for g in granted:
            scope(db, g)
            filters = ["service=%s"]
            args = [g["service"]]
            if status is not None:
                filters.append("status=%s")
                args.append(status)
            rows = db.execute(
                "SELECT id,org,project,service,environment,title,severity,status,shadow_mode,healthy_streak,"
                "first_seen_ns::text AS first_seen_ns,last_seen_ns::text AS last_seen_ns,"
                "resolved_ns::text AS resolved_ns,created_at FROM incidents WHERE "
                + " AND ".join(filters)
                + " ORDER BY first_seen_ns DESC LIMIT %s",
                [*args, limit],
            ).fetchall()
            all_rows.extend(rows)
        all_rows.sort(key=lambda r: int(r["first_seen_ns"]), reverse=True)
        return {"items": all_rows[:limit]}


@app.get("/api/v1/incidents/{incident_id}")
def get_incident(incident_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        inc = _find_incident(db, user, incident_id)
        hyps = db.execute(
            """SELECT rank, hypothesis_key, title, confidence_score, supporting_evidence, uncertainties
            FROM root_cause_hypotheses WHERE incident_id=%s ORDER BY rank ASC""",
            (incident_id,),
        ).fetchall()
        ev_count = db.execute(
            "SELECT count(*) AS cnt FROM incident_evidence WHERE incident_id=%s",
            (incident_id,),
        ).fetchone()["cnt"]
        return {
            "id": str(inc["id"]),
            "service": str(inc["service"]),
            "environment": str(inc["environment"]),
            "title": inc["title"],
            "severity": inc["severity"],
            "status": inc["status"],
            "shadow_mode": inc["shadow_mode"],
            "healthy_streak": inc["healthy_streak"],
            "first_seen_ns": str(inc["first_seen_ns"]),
            "last_seen_ns": str(inc["last_seen_ns"]),
            "resolved_ns": str(inc["resolved_ns"]) if inc["resolved_ns"] is not None else None,
            "evidence_count": ev_count,
            "hypotheses": hyps,
        }


@app.get("/api/v1/incidents/{incident_id}/timeline")
def get_incident_timeline(incident_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        inc = _find_incident(db, user, incident_id)
        return build_timeline(db, inc)


@app.post("/api/v1/intelligence/root-cause/{incident_id}")
def generate_root_cause(incident_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        inc = _find_incident(db, user, incident_id)
        require_service_role(db, user, inc["service"], {"org_admin", "sre_engineer", "developer"})
        hyps = rank_root_causes(db, inc)
        return {"incident_id": str(incident_id), "hypotheses": hyps}


FEEDBACK_CATEGORIES = {
    "true_positive",
    "false_positive",
    "known_recurring_issue",
    "unknown",
    "resolved",
}


def redact_export(obj):
    """Apply existing sensitive key and value redaction rules recursively for exported telemetry."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if SENSITIVE_KEY_RE.search(str(k)):
                out[k] = "[redacted]"
            else:
                out[k] = redact_export(v)
        return out
    if isinstance(obj, list):
        return [redact_export(x) for x in obj]
    if isinstance(obj, str):
        return SENSITIVE_VAL_RE.sub("[redacted]", obj)
    return obj


@app.get("/api/v1/incidents/{incident_id}/feedback")
def list_incident_feedback(incident_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        _find_incident(db, user, incident_id)
        rows = db.execute(
            """SELECT id::text AS id, incident_id::text AS incident_id, actor::text AS actor,
            author_email, category, note, created_at
            FROM incident_feedback WHERE incident_id=%s ORDER BY created_at ASC""",
            (incident_id,),
        ).fetchall()
        return {"items": rows}


class FeedbackCreate(BaseModel):
    category: str
    note: str = Field(default="", max_length=2000)


@app.post("/api/v1/incidents/{incident_id}/feedback", status_code=201)
def add_incident_feedback(incident_id: UUID, body: FeedbackCreate, request: Request):
    if body.category not in FEEDBACK_CATEGORIES:
        raise HTTPException(400, "Invalid feedback category.")
    user = actor(request)
    with database() as db:
        inc = _find_incident(db, user, incident_id)
        require_service_role(db, user, inc["service"], {"org_admin", "sre_engineer", "developer"})
        acct = db.execute("SELECT email FROM accounts WHERE id=%s", (user,)).fetchone()
        fb_id = uuid4()
        row = db.execute(
            """INSERT INTO incident_feedback(
                id,org,project,service,incident_id,actor,author_email,category,note
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            RETURNING id::text AS id, incident_id::text AS incident_id, actor::text AS actor,
                      author_email, category, note, created_at""",
            (
                fb_id,
                inc["org"],
                inc["project"],
                inc["service"],
                incident_id,
                user,
                acct["email"] if acct else "",
                body.category,
                SENSITIVE_VAL_RE.sub("[redacted]", body.note.strip()),
            ),
        ).fetchone()
        return row


@app.get("/api/v1/incidents/{incident_id}/reports")
def list_incident_reports(incident_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        _find_incident(db, user, incident_id)
        rows = db.execute(
            """SELECT id::text AS id, incident_id::text AS incident_id, version,
            created_by::text AS created_by, author_email, created_at
            FROM incident_reports WHERE incident_id=%s ORDER BY version DESC""",
            (incident_id,),
        ).fetchall()
        return {"items": rows}


@app.post("/api/v1/incidents/{incident_id}/reports", status_code=201)
def archive_incident_report(incident_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        inc = _find_incident(db, user, incident_id)
        require_service_role(db, user, inc["service"], {"org_admin", "sre_engineer", "developer"})
        acct = db.execute("SELECT email FROM accounts WHERE id=%s", (user,)).fetchone()
        author_email = acct["email"] if acct else ""

        tl_data = build_timeline(db, inc)
        tl = tl_data["timeline"]
        metric_events = [e for e in tl if e["signal"] in ("metric_anomaly", "metric_interval")]
        trigger_metric = next((e for e in tl if e["signal"] == "metric_anomaly"), None)
        last_anom_idx = max((i for i, e in enumerate(metric_events) if e["signal"] == "metric_anomaly"), default=-1)
        recovery_evidence = (
            [e for e in metric_events[last_anom_idx + 1 :] if e["signal"] == "metric_interval"]
            if last_anom_idx >= 0
            else []
        )

        trigger_model = db.execute(
            """SELECT m.model_version_id::text AS model_version_id, mv.model_name, mv.version,
            m.anomaly_score, m.threshold, m.event_ns::text AS event_ns
            FROM metric_anomaly_scores m
            JOIN model_versions mv ON mv.id=m.model_version_id
            WHERE m.service=%s AND m.environment=%s AND m.event_ns>=%s AND m.predicted_anomaly=true
            ORDER BY m.event_ns ASC LIMIT 1""",
            (inc["service"], inc["environment"], inc["first_seen_ns"]),
        ).fetchone()

        evidence_rows = db.execute(
            """SELECT signal_type, source_event_id::text AS source_event_id,
            event_ns::text AS event_ns, summary
            FROM incident_evidence WHERE incident_id=%s ORDER BY event_ns ASC""",
            (incident_id,),
        ).fetchall()

        hyps = db.execute(
            """SELECT rank, hypothesis_key, title, confidence_score, supporting_evidence, uncertainties
            FROM root_cause_hypotheses WHERE incident_id=%s ORDER BY rank ASC""",
            (incident_id,),
        ).fetchall()

        feedback = db.execute(
            """SELECT id::text AS id, actor::text AS actor, author_email, category, note, created_at
            FROM incident_feedback WHERE incident_id=%s ORDER BY created_at ASC""",
            (incident_id,),
        ).fetchall()

        snapshot = redact_export(
            {
                "incident": {
                    "id": str(inc["id"]),
                    "org": str(inc["org"]),
                    "project": str(inc["project"]),
                    "service": str(inc["service"]),
                    "environment": str(inc["environment"]),
                    "title": inc["title"],
                    "severity": inc["severity"],
                    "status": inc["status"],
                    "shadow_mode": inc["shadow_mode"],
                    "healthy_streak": inc["healthy_streak"],
                    "first_seen_ns": str(inc["first_seen_ns"]),
                    "last_seen_ns": str(inc["last_seen_ns"]),
                    "resolved_ns": str(inc["resolved_ns"]) if inc["resolved_ns"] is not None else None,
                },
                "triggering_score": trigger_model or (trigger_metric["detail"] if trigger_metric else None),
                "supporting_evidence_ids": evidence_rows,
                "hypotheses": hyps,
                "recovery_evidence": recovery_evidence,
                "operator_feedback": feedback,
                "timeline": tl,
                "dependencies": tl_data["dependencies"],
                "log_intelligence_status": tl_data["log_intelligence_status"],
            }
        )
        ver_row = db.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 AS next_ver FROM incident_reports WHERE incident_id=%s",
            (incident_id,),
        ).fetchone()
        rep_id = uuid4()
        row = db.execute(
            """INSERT INTO incident_reports(
                id,org,project,service,incident_id,version,created_by,author_email,snapshot
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
            RETURNING id::text AS id, incident_id::text AS incident_id, service::text AS service,
                      version, created_by::text AS created_by, author_email, created_at, snapshot""",
            (
                rep_id,
                inc["org"],
                inc["project"],
                inc["service"],
                incident_id,
                ver_row["next_ver"],
                user,
                author_email,
                json.dumps(snapshot, default=str),
            ),
        ).fetchone()
        return row


def _find_report(db, user: str, report_id: UUID):
    granted = db.execute(grants, (user,)).fetchall()
    for g in granted:
        scope(db, g)
        row = db.execute(
            """SELECT id::text AS id, incident_id::text AS incident_id, service::text AS service,
            version, created_by::text AS created_by, author_email, created_at, snapshot
            FROM incident_reports WHERE id=%s""",
            (report_id,),
        ).fetchone()
        if row:
            return row
    raise HTTPException(404)


@app.get("/api/v1/reports/{report_id}")
def get_report(report_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        return _find_report(db, user, report_id)


@app.get("/api/v1/reports/{report_id}/download")
def download_report(report_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        rep = _find_report(db, user, report_id)
    payload = {
        "report_id": rep["id"],
        "incident_id": rep["incident_id"],
        "version": rep["version"],
        "created_by": rep["created_by"],
        "author_email": rep["author_email"],
        "created_at": rep["created_at"].isoformat() if hasattr(rep["created_at"], "isoformat") else str(rep["created_at"]),
        "snapshot": rep["snapshot"],
    }
    return Response(
        content=json.dumps(payload, indent=2, default=str),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="incident-{rep["incident_id"]}-v{rep["version"]}.json"'},
    )


@app.get("/api/v1/reports/{report_id}/download/pdf")
def download_report_pdf(report_id: UUID, request: Request):
    user = actor(request)
    with database() as db:
        rep = _find_report(db, user, report_id)
        inc_snap = (rep.get("snapshot") or {}).get("incident") or {}
        org_row = (
            db.execute("SELECT name FROM organizations WHERE id=%s", (inc_snap.get("org"),)).fetchone()
            if inc_snap.get("org")
            else None
        )
        proj_row = (
            db.execute("SELECT name FROM projects WHERE id=%s", (inc_snap.get("project"),)).fetchone()
            if inc_snap.get("project")
            else None
        )
        svc_row = (
            db.execute("SELECT name FROM services WHERE id=%s", (rep["service"],)).fetchone()
            if rep.get("service")
            else None
        )
    pdf_bytes = render_report_pdf(
        rep,
        org_name=org_row["name"] if org_row else "",
        project_name=proj_row["name"] if proj_row else "",
        service_name=svc_row["name"] if svc_row else "",
    )
    safe_inc = re.sub(r"[^A-Za-z0-9_-]+", "-", str(rep["incident_id"])).strip("-") or "report"
    safe_ver = int(rep["version"])
    filename = f"incident-{safe_inc}-v{safe_ver}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


SENSITIVE_KEY_RE = re.compile(
    r"(password|secret|token|api[_-]?key|authorization|cookie|credential|private[_-]?key)",
    re.IGNORECASE,
)
SENSITIVE_VAL_RE = re.compile(
    r"(Bearer\s+[A-Za-z0-9._\-]+|(?:password|secret|token|api[_-]?key)\s*[:=]\s*\S+)",
    re.IGNORECASE,
)


def scope_ids(identity):
    return {
        k: str(identity[k])
        for k in ("org", "project", "environment", "service", "integration")
    }


def redact_body(body: str, service_name: str) -> str:
    if service_name == "checkout":
        # The demo profile permits one message template. All other free text is masked.
        return body if body == "payment went through" else "[redacted]"
    return SENSITIVE_VAL_RE.sub("[redacted]", body)


def sanitize_attrs(attrs: dict) -> dict:
    clean = {}
    for k, v in attrs.items():
        if len(clean) >= 32:
            break
        normalized = k.lower().replace(".", "_").replace("-", "_").removeprefix("x_")
        if normalized in reserved:
            raise ValueError()
        clean[str(k)[:128]] = (
            "[redacted]" if SENSITIVE_KEY_RE.search(str(k)) else str(v)[:512]
        )
    return clean


def resolve_integration(request: Request):
    key = digest(token(request))
    with database() as db:
        identity = db.execute(
            """SELECT i.org,i.project,i.environment,i.service,i.id AS integration,s.name,
            COALESCE(q.max_events_per_minute, 6000) AS max_events_per_minute,
            COALESCE(q.max_queue_depth, 10000) AS max_queue_depth
            FROM keys k
            JOIN integrations i ON i.id=k.integration
            JOIN services s ON s.id=i.service
            LEFT JOIN telemetry_quotas q ON q.org=i.org AND q.project=i.project
            WHERE digest=%s AND NOT revoked AND expires_at>now()""",
            (key,),
        ).fetchone()
    if not identity:
        raise HTTPException(401)
    if any(k.replace("-", "_").removeprefix("x_") in reserved for k in request.headers):
        raise ValueError()
    return identity


def enforce_quota(identity, count: int):
    if count <= 0:
        return
    bucket = int(time.time() // 60)
    rkey = f"quota:{identity['project']}:{bucket}"
    try:
        current = queue.incrby(rkey, count)
        if current == count:
            queue.expire(rkey, 120)
    except RedisError:
        raise HTTPException(503, "Queue temporarily unavailable")
    if current > identity["max_events_per_minute"]:
        raise HTTPException(429)


def enqueue_stream(stream: str, items: list, max_depth: int = 10000):
    if not items:
        return
    # Atomic admission prevents concurrent exporters from overshooting the queue bound.
    try:
        accepted = queue.eval(
            """if redis.call('XLEN',KEYS[1]) + #ARGV > tonumber(KEYS[2]) then return 0 end
            for i,v in ipairs(ARGV) do redis.call('XADD',KEYS[1],'*','event',v) end return 1""",
            2,
            stream,
            str(max_depth),
            *[json.dumps(item) for item in items],
        )
    except RedisError:
        raise HTTPException(503, "Queue temporarily unavailable")
    if not accepted:
        raise HTTPException(429)


def fields(attrs):
    result = {}
    for kv in attrs:
        normalized = (
            kv.key.lower().replace(".", "_").replace("-", "_").removeprefix("x_")
        )
        if normalized in reserved or kv.key in result:
            raise ValueError()
        result[kv.key] = kv.value.string_value
        val = kv.value
        which = val.WhichOneof("value")
        if which == "int_value":
            result[kv.key] = str(val.int_value)
        elif which == "double_value":
            result[kv.key] = str(val.double_value)
        elif which == "bool_value":
            result[kv.key] = str(val.bool_value).lower()
        else:
            result[kv.key] = val.string_value
    return result


def valid_ns(ns: int, now: int) -> bool:
    return (now - 86400 * 10**9) <= ns <= (now + 300 * 10**9)


def envelopes(data, identity):
    request = ExportLogsServiceRequest.FromString(data)
    result = []
    now = time.time_ns()
    for resource in request.resource_logs:
        if fields(resource.resource.attributes).get("service.name") != identity["name"]:
            raise HTTPException(403)
        for batch in resource.scope_logs:
            fields(batch.scope.attributes)
            for record in batch.log_records:
                attributes = fields(record.attributes)
                uid = str(UUID(attributes["sre.event_id"]))
                body = record.body.string_value
                if (
                    not body
                    or len(body.encode()) > 8192
                    or len(attributes) > 32
                    or not now - 86400 * 10**9
                    <= record.time_unix_nano
                    <= now + 300 * 10**9
                    or not valid_ns(record.time_unix_nano, now)
                    or len(record.trace_id) not in (0, 16)
                    or len(record.span_id) not in (0, 8)
                ):
                    raise ValueError()
                # The demo profile permits one message template. All other free text is masked.
                safe = body if body == "payment went through" else "[redacted]"
                result.append(
                    {
                        **{
                            k: str(identity[k])
                            for k in (
                                "org",
                                "project",
                                "environment",
                                "service",
                                "integration",
                            )
                        },
                        **scope_ids(identity),
                        "source_event_id": uid,
                        "event_ns": record.time_unix_nano,
                        "body": safe,
                        "body": redact_body(body, identity["name"]),
                        "severity": record.severity_text
                        if record.severity_text in ("INFO", "WARN", "ERROR")
                        else "",
                        "trace_id": record.trace_id.hex(),
                    }
                )
                if len(result) > 256:
                    raise ValueError()
    return result


def metric_envelopes(data, identity):
    request = ExportMetricsServiceRequest.FromString(data)
    result = []
    now = time.time_ns()
    base_scope = scope_ids(identity)
    for resource in request.resource_metrics:
        if fields(resource.resource.attributes).get("service.name") != identity["name"]:
            raise HTTPException(403)
        for batch in resource.scope_metrics:
            fields(batch.scope.attributes)
            for metric in batch.metrics:
                if not metric.name or len(metric.name) > 256:
                    raise ValueError()
                which = metric.WhichOneof("data")
                if which == "gauge":
                    points = metric.gauge.data_points
                    mtype = "gauge"
                elif which == "sum":
                    points = metric.sum.data_points
                    mtype = "sum"
                else:
                    continue
                for pt in points:
                    attrs = sanitize_attrs(fields(pt.attributes))
                    ns = pt.time_unix_nano or now
                    if not valid_ns(ns, now):
                        raise ValueError()
                    val = (
                        float(pt.as_int)
                        if pt.WhichOneof("value") == "as_int"
                        else float(pt.as_double)
                    )
                    raw_id = attrs.get("sre.event_id")
                    uid = (
                        str(UUID(raw_id))
                        if raw_id
                        else str(
                            uuid5(
                                NAMESPACE_URL,
                                f"{identity['integration']}:{metric.name}:{ns}:{val}:{sorted(attrs.items())}",
                            )
                        )
                    )
                    result.append(
                        {
                            **base_scope,
                            "source_event_id": uid,
                            "event_ns": ns,
                            "metric_name": metric.name,
                            "metric_type": mtype,
                            "unit": metric.unit[:32],
                            "value_double": val,
                            "attributes": attrs,
                        }
                    )
                    if len(result) > 256:
                        raise ValueError()
    return result


SPAN_KINDS = {0: "UNSPECIFIED", 1: "INTERNAL", 2: "SERVER", 3: "CLIENT", 4: "PRODUCER", 5: "CONSUMER"}
SPAN_STATUS = {0: "UNSET", 1: "OK", 2: "ERROR"}


def trace_envelopes(data, identity):
    request = ExportTraceServiceRequest.FromString(data)
    result = []
    now = time.time_ns()
    base_scope = scope_ids(identity)
    for resource in request.resource_spans:
        if fields(resource.resource.attributes).get("service.name") != identity["name"]:
            raise HTTPException(403)
        for batch in resource.scope_spans:
            fields(batch.scope.attributes)
            for sp in batch.spans:
                if (
                    not sp.name
                    or len(sp.trace_id) != 16
                    or len(sp.span_id) != 8
                    or len(sp.parent_span_id) not in (0, 8)
                    or sp.end_time_unix_nano < sp.start_time_unix_nano
                    or not valid_ns(sp.start_time_unix_nano, now)
                ):
                    raise ValueError()
                attrs = sanitize_attrs(fields(sp.attributes))
                trace_hex = sp.trace_id.hex()
                span_hex = sp.span_id.hex()
                raw_id = attrs.get("sre.event_id")
                uid = (
                    str(UUID(raw_id))
                    if raw_id
                    else str(
                        uuid5(
                            NAMESPACE_URL,
                            f"{identity['integration']}:{trace_hex}:{span_hex}",
                        )
                    )
                )
                result.append(
                    {
                        **base_scope,
                        "source_event_id": uid,
                        "trace_id": trace_hex,
                        "span_id": span_hex,
                        "parent_span_id": sp.parent_span_id.hex(),
                        "name": sp.name[:256],
                        "kind": SPAN_KINDS.get(sp.kind, "UNSPECIFIED"),
                        "status_code": SPAN_STATUS.get(sp.status.code, "UNSET"),
                        "start_ns": sp.start_time_unix_nano,
                        "end_ns": sp.end_time_unix_nano,
                        "duration_ns": sp.end_time_unix_nano - sp.start_time_unix_nano,
                        "attributes": attrs,
                    }
                )
                if len(result) > 256:
                    raise ValueError()
    return result


def otlp_error(code, message):
    return Response(
        Status(message=message).SerializeToString(), status_code=code, media_type=media
    )


async def read_otlp_body(request: Request) -> bytes:
    if (
        request.headers.get("content-type") != media
        or request.headers.get("content-encoding", "identity") != "identity"
    ):
        raise HTTPException(415)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413)
        data.extend(chunk)
    return bytes(data)


async def handle_otlp(request: Request, parser, stream: str, response_cls):
    try:
        identity = resolve_integration(request)
        raw = await read_otlp_body(request)
        items = parser(raw, identity)
        enforce_quota(identity, len(items))
        enqueue_stream(stream, items, identity["max_queue_depth"])
        return Response(response_cls().SerializeToString(), media_type=media)
    except HTTPException as err:
        response = otlp_error(err.status_code, "export rejected")
        if err.status_code == 429:
            response.headers["Retry-After"] = "5"
        return response
    except (ValueError, KeyError, DecodeError):
        return otlp_error(400, "invalid batch")
    except (RedisError, OperationalError):
        return otlp_error(503, "temporarily unavailable")


@app.post("/v1/logs")
async def ingest(request: Request):
    return await handle_otlp(request, envelopes, STREAM, ExportLogsServiceResponse)


@app.post("/v1/metrics")
async def ingest_metrics(request: Request):
    return await handle_otlp(
        request, metric_envelopes, METRICS_STREAM, ExportMetricsServiceResponse
    )


@app.post("/v1/traces")
async def ingest_traces(request: Request):
    return await handle_otlp(
        request, trace_envelopes, TRACES_STREAM, ExportTraceServiceResponse
    )


class IngestLogItem(BaseModel):
    source_event_id: UUID | None = None
    event_ns: int | None = None
    body: str = Field(min_length=1, max_length=8192)
    severity: str = Field(default="INFO", max_length=16)
    trace_id: str = Field(default="", max_length=32)


class IngestLogsBatch(BaseModel):
    service_name: str | None = None
    items: list[IngestLogItem] = Field(max_length=256)


class IngestMetricItem(BaseModel):
    source_event_id: UUID | None = None
    event_ns: int | None = None
    metric_name: str = Field(min_length=1, max_length=256)
    metric_type: str = Field(default="gauge", max_length=32)
    unit: str = Field(default="", max_length=32)
    value: float
    attributes: dict[str, str | int | float | bool] = Field(default_factory=dict)


class IngestMetricsBatch(BaseModel):
    service_name: str | None = None
    items: list[IngestMetricItem] = Field(max_length=256)


class IngestTraceItem(BaseModel):
    source_event_id: UUID | None = None
    trace_id: str = Field(min_length=32, max_length=32)
    span_id: str = Field(min_length=16, max_length=16)
    parent_span_id: str = Field(default="", max_length=16)
    name: str = Field(min_length=1, max_length=256)
    kind: str = Field(default="INTERNAL", max_length=32)
    status_code: str = Field(default="OK", max_length=16)
    start_ns: int
    end_ns: int
    attributes: dict[str, str | int | float | bool] = Field(default_factory=dict)


class IngestTracesBatch(BaseModel):
    service_name: str | None = None
    items: list[IngestTraceItem] = Field(max_length=256)


class IngestDeploymentItem(BaseModel):
    source_event_id: UUID | None = None
    event_ns: int | None = None
    version: str = Field(min_length=1, max_length=128)
    environment_name: str = Field(default="production", max_length=64)
    commit_sha: str = Field(default="", max_length=64)
    deployed_by: str = Field(default="", max_length=128)
    metadata: dict[str, str | int | float | bool] = Field(default_factory=dict)


class IngestDeploymentsBatch(BaseModel):
    service_name: str | None = None
    items: list[IngestDeploymentItem] = Field(max_length=256)


def check_json_service(service_name: str | None, identity):
    if service_name is not None and service_name != identity["name"]:
        raise HTTPException(403)


@app.post("/api/v1/ingest/logs")
def ingest_json_logs(batch: IngestLogsBatch, request: Request):
    identity = resolve_integration(request)
    check_json_service(batch.service_name, identity)
    now = time.time_ns()
    base = scope_ids(identity)
    items = []
    for item in batch.items:
        ns = item.event_ns or now
        if not valid_ns(ns, now):
            raise HTTPException(400)
        if item.trace_id and not re.fullmatch(r"[0-9a-fA-F]{32}", item.trace_id):
            raise HTTPException(400)
        items.append(
            {
                **base,
                "source_event_id": str(item.source_event_id or uuid4()),
                "event_ns": ns,
                "body": redact_body(item.body, identity["name"]),
                "severity": item.severity if item.severity in ("INFO", "WARN", "ERROR") else "",
                "trace_id": item.trace_id.lower(),
            }
        )
    enforce_quota(identity, len(items))
    enqueue_stream(STREAM, items, identity["max_queue_depth"])
    return {"accepted": len(items)}


@app.post("/api/v1/ingest/metrics")
def ingest_json_metrics(batch: IngestMetricsBatch, request: Request):
    identity = resolve_integration(request)
    check_json_service(batch.service_name, identity)
    now = time.time_ns()
    base = scope_ids(identity)
    items = []
    for item in batch.items:
        ns = item.event_ns or now
        if not valid_ns(ns, now):
            raise HTTPException(400)
        try:
            attrs = sanitize_attrs(item.attributes)
        except ValueError:
            raise HTTPException(400)
        items.append(
            {
                **base,
                "source_event_id": str(item.source_event_id or uuid4()),
                "event_ns": ns,
                "metric_name": item.metric_name,
                "metric_type": item.metric_type,
                "unit": item.unit,
                "value_double": float(item.value),
                "attributes": attrs,
            }
        )
    enforce_quota(identity, len(items))
    enqueue_stream(METRICS_STREAM, items, identity["max_queue_depth"])
    return {"accepted": len(items)}


@app.post("/api/v1/ingest/traces")
def ingest_json_traces(batch: IngestTracesBatch, request: Request):
    identity = resolve_integration(request)
    check_json_service(batch.service_name, identity)
    now = time.time_ns()
    base = scope_ids(identity)
    items = []
    for item in batch.items:
        if (
            item.end_ns < item.start_ns
            or not valid_ns(item.start_ns, now)
            or not re.fullmatch(r"[0-9a-fA-F]{32}", item.trace_id)
            or not re.fullmatch(r"[0-9a-fA-F]{16}", item.span_id)
            or (item.parent_span_id and not re.fullmatch(r"[0-9a-fA-F]{16}", item.parent_span_id))
        ):
            raise HTTPException(400)
        try:
            attrs = sanitize_attrs(item.attributes)
        except ValueError:
            raise HTTPException(400)
        items.append(
            {
                **base,
                "source_event_id": str(item.source_event_id or uuid4()),
                "trace_id": item.trace_id.lower(),
                "span_id": item.span_id.lower(),
                "parent_span_id": item.parent_span_id.lower(),
                "name": item.name,
                "kind": item.kind,
                "status_code": item.status_code,
                "start_ns": item.start_ns,
                "end_ns": item.end_ns,
                "duration_ns": item.end_ns - item.start_ns,
                "attributes": attrs,
            }
        )
    enforce_quota(identity, len(items))
    enqueue_stream(TRACES_STREAM, items, identity["max_queue_depth"])
    return {"accepted": len(items)}


@app.post("/api/v1/ingest/deployments")
def ingest_json_deployments(batch: IngestDeploymentsBatch, request: Request):
    identity = resolve_integration(request)
    check_json_service(batch.service_name, identity)
    now = time.time_ns()
    base = scope_ids(identity)
    items = []
    for item in batch.items:
        ns = item.event_ns or now
        if not valid_ns(ns, now):
            raise HTTPException(400)
        try:
            meta = sanitize_attrs(item.metadata)
        except ValueError:
            raise HTTPException(400)
        items.append(
            {
                **base,
                "source_event_id": str(item.source_event_id or uuid4()),
                "event_ns": ns,
                "version": item.version,
                "environment_name": item.environment_name,
                "commit_sha": item.commit_sha,
                "deployed_by": item.deployed_by,
                "metadata": meta,
            }
        )
    enforce_quota(identity, len(items))
    enqueue_stream(DEPLOYMENTS_STREAM, items, identity["max_queue_depth"])
    return {"accepted": len(items)}


@app.middleware("http")
async def no_cache(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
@app.get("/login")
@app.get("/signup")
@app.get("/home")
def home():
    return FileResponse("frontend/dist/index.html")


app.mount("/assets", StaticFiles(directory="frontend/dist/assets"), name="assets")
app.mount("/images", StaticFiles(directory="frontend/dist/images"), name="images")
