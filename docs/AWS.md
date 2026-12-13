# AWS EC2 Deployment Guide (Ubuntu 24.04 LTS + Docker Compose)

This guide walks you through deploying **SRE Intelligence** to an AWS EC2 instance using Docker Compose (`compose.yaml` + `compose.aws.yaml`), Caddy automatic HTTPS, and verified frozen ML artifacts.

---

## 1. AWS Account & EC2 Instance Preparation

1. **EC2 Instance**:
   - **OS**: Ubuntu Server 24.04 LTS (`x86_64`)
   - **Recommended size**: `t3.xlarge` or `m6i.xlarge` (`4 vCPU`, `16 GB RAM`) for full stack + PyTorch CPU inference
   - **Storage**: `60 GB` encrypted `gp3` EBS root volume
   - **IAM Instance Role** (optional): Attach an IAM role with `s3:PutObject` / `s3:GetObject` / `s3:ListBucket` on your private backup bucket if enabling `S3_BACKUP_BUCKET`. **Do not** store AWS access keys on the EC2 instance.
2. **Security Group Inbound Rules**:
   - `22/tcp` (SSH) — **Your IP only**
   - `80/tcp` (HTTP) — `0.0.0.0/0` (for Let's Encrypt ACME challenge + HTTPS redirect)
   - `443/tcp` (HTTPS) — `0.0.0.0/0` (Caddy public HTTPS)
   - **Keep private** (never open in Security Group): `5432` (PostgreSQL), `6379` (Redis), `8443` (internal FastAPI), `4317`/`4318` (OTel Collector), worker, and demo services.
3. **PEM Key Permissions** (on your laptop):
   ```sh
   chmod 600 /path/to/sre-aws.pem
   ```

---

## 2. Install Docker & Prerequisites on EC2

SSH into the new EC2 instance:
```sh
ssh -i /path/to/sre-aws.pem ubuntu@SERVER_IP
```
On your **laptop**, upload the repository and approved model artifacts automatically (this validates SHA-256 hashes locally, syncs source code excluding `.env`/`.local`/venvs/`node_modules`, uploads only approved model weights, and re-verifies SHA-256 hashes on the remote host):

```sh
bash deploy/aws/upload.sh \
  ubuntu@SERVER_IP \
  /path/to/sre-aws.pem \
  "/home/mohan-r220325/Desktop/SRE Intelligence/.local" \
  all
```
> Use `metrics` instead of `all` as the 4th argument if you want `MODEL_MODE=metrics` (excludes HDFS Transformer artifacts and restricts deployment to `orders-api` metrics + forecasting).

Now on the **EC2 instance**, run the idempotent installer:
```sh
cd ~/SRE_INT
bash deploy/aws/install.sh
```
*(If Docker group membership was just added, reconnect your SSH session once.)*

---

## 3. Domain, HTTPS & Production Environment Variables

1. **DNS**: Point an `A` record for your domain (e.g. `sre.example.com`) to the EC2 Elastic IP.
2. **Create `.env` on EC2**:
   ```sh
   cd ~/SRE_INT
   cp .env.production.example .env
   chmod 600 .env
   ```
3. **Generate strong random secrets** (run `openssl rand -hex 32` for each):
   - `PG_ADMIN`, `PG_READER`, `PG_WRITER`, `REDIS_PASS`, `SIGNING_KEY`
   - `A_PASSWORD`, `B_PASSWORD`, `A_KEY` (`sre_...`), `B_KEY` (`sre_...`)
   - `BACKUP_KEY`, `BACKUP_SIGNING_KEY`
4. **Set origin & TLS domain**:
   - `SRE_DOMAIN=sre.example.com`
   - `UI_ORIGIN=https://sre.example.com`
   - `PUBLIC_APP_URL=https://sre.example.com`
   - `MODEL_MODE=all` (or `metrics`)
   - `RESET_OUTBOX_ENABLED=0` and your real `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TLS=starttls`

---

## 4. Start, Verify & Private SSH-Tunnel Testing

Start the production stack (`db`, `redis`, `seed`, `api`, `worker`, `collector`, `caddy`):
```sh
cd ~/SRE_INT
./deploy/aws/start.sh
```

- **Private testing before DNS is ready**: Open an SSH tunnel from your laptop:
  ```sh
  ssh -i /path/to/sre-aws.pem -L 18443:127.0.0.1:18443 ubuntu@SERVER_IP
  ```
  Then open `https://localhost:18443` (with `UI_ORIGIN=https://localhost:18443` temporarily in `.env`, updating to `https://sre.example.com` once DNS is active).
- **Verify models & services anytime**:
  ```sh
  ./deploy/aws/verify.sh
  ./deploy/aws/status.sh
  ```

---

## 5. Admin Onboarding & Connecting Real Applications

1. Open `https://sre.example.com` → **Create account** (or sign in as `operator-a@sre.local` using `A_PASSWORD`, then rotate/disable demo credentials).
2. Open **Onboarding & Settings → Connect a source**:
   - **Choose a project** → **Choose a service** → **Generate integration key**.
   - **Application logs/metrics/traces**: Send OTLP/HTTP or JSON payloads to `/api/v1/ingest/logs`, `/api/v1/ingest/metrics`, `/api/v1/ingest/traces`, or `/api/v1/ingest/deployments` with `Authorization: Bearer <YOUR_INTEGRATION_KEY>`.
   - **Continuous GitHub Status connector** (optional): Set `GITHUB_INGEST_KEY` in `.env` and start:
     ```sh
     ./deploy/aws/dc --profile connectors up -d github-connector
     ```
   - **Optional `orders-api` demo profile** (to test trained metric models):
     ```sh
     ./deploy/aws/dc --profile phase2 up -d owned-app
     ```
     *(Full OTel Demo workloads are behind `--profile demo` and excluded from default production startup.)*

---

## 6. Backups, Retention, Updates & Rollback

- **Encrypted Backup** (PostgreSQL dump + model artifacts + HMAC-signed manifest, optional S3 sync via IAM role):
  ```sh
  ./deploy/aws/backup.sh
  ```
- **Recommended vs Implemented Backup Policy**:
  - *Implemented telemetry retention* (`backend/retention_cleanup.py`): `7` days for `log_events` and `checkout:quarantine`, `24` hours for acknowledged Redis stream entries (`erasure_ledger.jsonl` and `erasure_checkpoint.json` are never deleted).
  - *Recommended off-host backup schedule*: Hourly or daily `deploy/aws/backup.sh` via `cron`/`systemd` with `30`-day S3 lifecycle expiration (configure S3 lifecycle rules in AWS Console).
- **Restore & Erasure Reconciliation**: Follow `docs/DEPLOYMENT.md` (`backend.reconcile_erasures` gate before reopening `api` and `worker`).
- **Safe Update** (never run `docker compose down -v` in production):
  ```sh
  ./deploy/aws/update.sh
  ```
- **Graceful Stop / Restart**:
  ```sh
  ./deploy/aws/stop.sh
  ./deploy/aws/start.sh
  ```

---

## 7. Troubleshooting & Cost Considerations

- **Caddy TLS not issuing**: Confirm `80/tcp` and `443/tcp` are open in the EC2 Security Group and DNS `A` record resolves to the EC2 IP.
- **Session refresh returns `403`**: Ensure `UI_ORIGIN` and `PUBLIC_APP_URL` in `.env` match the exact `https://...` URL in your browser.
- **`worker` refuses to start**: Check `./deploy/aws/dc logs worker` — either a model artifact hash failed `backend.model_verify` or `.reopen_gate.json` requires `backend.reconcile_erasures`.
- **Cost control**: Stop the EC2 instance when idle (`aws ec2 stop-instances` or AWS Console); EBS volumes and Elastic IPs incur small storage/idle fees while stopped.
