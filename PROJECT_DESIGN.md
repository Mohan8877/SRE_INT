Technical Design Document: AI Software Reliability Engineer

Project selected
Industry-level ML/DL
Design phase — no coding yet

Proposed product name: SRE Intelligence
Project category: Artificial Intelligence · Machine Learning · Deep Learning · AIOps · DevOps · Observability
Product vision: Build an intelligent software reliability platform that continuously monitors applications, understands their operational behavior, detects anomalies, predicts failures, correlates incidents, and helps developers identify the underlying causes of production problems.
This should be developed as a real software product, not simply an ML model with a dashboard.
The system should be capable of connecting to actual applications, collecting their telemetry, learning their normal operating patterns, detecting abnormal behavior, and providing actionable intelligence to developers and infrastructure engineers.
1. Executive summary
1.1 The problem we are solving
Modern applications consist of multiple interconnected services.
For example, an e-commerce application might contain:
Authentication service.
User service.
Product service.
Payment service.
Order service.
Database.
Redis cache.
Background workers.
External APIs.
When something goes wrong, developers usually have to inspect several independent tools.
Consider this situation:
Example production incident
Simulated incident
850 ms
API latency
18%
HTTP 500 errors
92%
Database CPU
1.8 GB
Memory consumption
What developers currently need to investigate:
Which service started failing?
Did a recent deployment introduce the problem?
Is the database responsible?
Are other services affected?
Is this a recurring issue?
Will the problem become worse?
Traditional monitoring systems can display these measurements and generate threshold-based alerts.
Our product goes further.
It should analyze the relationship between logs, metrics, traces, deployments, and historical incidents to generate an evidence-based explanation of what might be happening.
1.2 The proposed solution
SRE Intelligence will provide six major capabilities.
1. Real-Time Observability
Collect logs, metrics, traces, and application events from connected services.
2. Deep Learning Anomaly Detection
Learn normal application behavior and identify unexpected patterns.
3. Intelligent Incident Correlation
Connect related errors, logs, metrics, traces, and service dependencies.
4. Root-Cause Analysis Assistance
Rank possible causes using evidence from telemetry and service relationships.
5. Predictive Reliability
Forecast latency, resource consumption, and potential service degradation.
6. Intelligent Incident Reports
Generate technical explanations, supporting evidence, recommended investigation steps, and incident timelines.
Core principle: ML/DL makes the system intelligent, but deterministic software engineering controls what the system is allowed to do.
The product should never pretend a predicted root cause is a confirmed fact.
2. Product objectives and requirements
2.1 Primary objectives
ID
Objective
Expected result
OBJ-01
Telemetry ingestion
Receive data from real applications
OBJ-02
Log intelligence
Understand application log patterns
OBJ-03
Anomaly detection
Identify abnormal system behavior
OBJ-04
Incident correlation
Group related operational events
OBJ-05
Root-cause assistance
Rank probable causes with evidence
OBJ-06
Failure prediction
Predict possible service degradation
OBJ-07
Service dependency analysis
Understand relationships between services
OBJ-08
Developer assistance
Provide actionable investigation reports
OBJ-09
Production readiness
Secure, scalable, observable deployment
OBJ-10
Model lifecycle
Evaluate, version, monitor, and retrain models
2.2 User roles
The application will initially support four roles.
Role
Permissions
Organization Admin
Manage organization, users, integrations, settings
SRE / DevOps Engineer
View telemetry, incidents, predictions, reports
Developer
View assigned services and investigate incidents
Viewer
Read-only access to permitted dashboards
Every organization must have isolated data. A developer from one organization must never access another organization's telemetry.
2.3 Functional requirements
FR-01: Account management
Registration and login.
Organization creation.
Role-based access control.
API key management.
Session management.
FR-02: Application integration
Register monitored applications.
Generate ingestion credentials.
Connect OpenTelemetry collectors.
Configure services and environments.
Verify incoming telemetry.
FR-03: Telemetry management
Ingest structured logs.
Collect metrics.
Receive distributed traces.
Normalize events.
Store and query historical information.
FR-04: ML intelligence
Detect log anomalies.
Detect metric anomalies.
Identify unusual error sequences.
Correlate multiple events.
Forecast system behavior.
Generate root-cause hypotheses.
FR-05: Incident management
Create incidents.
Assign severity.
Group related alerts.
Track incident status.
Record investigation notes.
Resolve and close incidents.
FR-06: Reporting
Service health reports.
Incident timelines.
Model prediction reports.
Anomaly trends.
Performance reports.
2.4 Non-functional requirements
Category
Requirement
Performance
Low-latency ingestion and inference
Reliability
Recoverable ingestion and processing
Security
Encryption, tenant isolation, authentication
Scalability
Horizontal scaling of ingestion and workers
Availability
Health checks and graceful degradation
Maintainability
Modular architecture and versioned APIs
Explainability
Evidence supporting ML predictions
Observability
Logs, metrics, traces for the platform itself
These are design requirements. Specific service-level targets will be established through load testing rather than assumed.
3. System architecture
This is the most important part of the design.
I recommend a modular, event-driven architecture with independently deployable ML inference workers.
We should not put telemetry ingestion, model training, inference, and frontend operations into one FastAPI application. They have different resource requirements and scaling characteristics.
3.1 High-level architecture
SRE Intelligence — System Architecture
External monitored applications
FastAPI · Django · Node.js · Java · Docker · Kubernetes
OpenTelemetry / OTLP
Telemetry collection layer
OpenTelemetry Collector · SDKs · Ingestion API
Streaming and processing layer
Redis Streams initially · Kafka at larger scale
Log intelligence
Parsing · Embeddings · Sequence models
Metric intelligence
Forecasting · Anomaly detection
Trace intelligence
Latency · Dependency analysis
Incident intelligence
Correlation · Root-cause ranking
Intelligence orchestration engine
Evidence correlation · Confidence calibration · Incident lifecycle
FastAPI backend and WebSocket gateway
SRE Intelligence Web Dashboard
Live monitoring · Incidents · Predictions · Reports
Supporting infrastructure: PostgreSQL, Redis, object storage, model registry, audit logging, monitoring and deployment automation.
3.2 Recommended technology stack
I recommend the following technologies for the first production-oriented implementation.
Layer
Technology
Reason
Frontend
React + TypeScript + Vite
Interactive dashboard
UI
Tailwind CSS + component library
Consistent interface
Charts
Apache ECharts
Large time-series visualizations
Backend
Python + FastAPI
API and integration layer
ML framework
PyTorch
Custom neural networks
NLP
Hugging Face Transformers
Pretrained model fine-tuning
Data processing
Pandas + NumPy + Polars
Feature engineering
Streaming
Redis Streams
Initial event processing
Future streaming
Apache Kafka
High-volume distributed ingestion
Primary database
PostgreSQL
Organizations, services, incidents
Time-series storage
TimescaleDB
Metrics and time-series queries
Log storage
ClickHouse
High-volume analytical log queries
Cache
Redis
Short-lived state and caching
Object storage
S3-compatible storage
Dataset and model artifacts
Experiment tracking
MLflow
Experiments and model registry
Telemetry standard
OpenTelemetry
Instrumentation
Infrastructure metrics
Prometheus
Platform monitoring
Dashboards
Grafana
Infrastructure observability
Containers
Docker
Deployment
CI/CD
GitHub Actions
Automated validation and deployment
Important storage decision: PostgreSQL, TimescaleDB, and ClickHouse should not all be mandatory in the first prototype. Begin with PostgreSQL and Redis. Add TimescaleDB and ClickHouse when workload measurements justify their operational cost.
OpenTelemetry is the collection standard because its ecosystem supports logs, metrics, traces, instrumentation, and collector pipelines. Its semantic conventions also help standardize telemetry across different services.
OpenTelemetry+2

3.3 Service decomposition
The backend should be divided into logical services.
Service
Responsibility
API Gateway
Authentication, authorization, API routing
Identity Service
Users, organizations, permissions
Integration Service
Application and collector registration
Telemetry Ingestion
Receive and validate telemetry
Processing Worker
Normalize and enrich events
Log Intelligence Worker
Parse logs and detect anomalies
Metric Intelligence Worker
Analyze metrics and forecast
Trace Intelligence Worker
Analyze spans and service dependencies
Incident Engine
Correlate events and manage incidents
Prediction Engine
Produce future risk estimates
Notification Service
Send incident notifications
Model Management Service
Load, version, and evaluate models
Reporting Service
Generate incident and reliability reports
Initially, these can be separate Python modules and worker processes within a single repository. Separate deployment is introduced when scaling requires it.
This avoids unnecessary microservice complexity while preserving clear service boundaries.
4. Machine Learning and Deep Learning design
This is the core technical differentiator of the project.
I propose five main ML/DL subsystems.
4.1 Model architecture overview
Model 1 — Log Intelligence
Input: application logs and event sequences
Log message
Template extraction + tokenization
Fine-tuned Transformer embeddings
Custom Log Sequence Transformer
Anomaly score + event classification
Model 2 — Metric Intelligence
Input: CPU, RAM, latency, throughput, errors
Multivariate time-series windows
Feature normalization + temporal encoding
LSTM Autoencoder
Temporal CNN
Anomaly detection + forecasting
Model 3 — Incident Correlation
Logs + Metrics + Traces + Deployment events
Embeddings + temporal relationships + service graph
Correlated incident candidates
Model 4 — Root-Cause Ranking
Incident evidence + service dependency graph
Graph model + causal investigation rules
Ranked root-cause hypotheses with evidence
Model 5 — Predictive Reliability
Historical telemetry and incident sequences
Multivariate temporal prediction model
Forecasts + calibrated degradation risk
These are proposed architectures, not pretrained components that we assume will already work on your production data.
4.2 Model 1: Log Intelligence Engine
Objective: Learn normal log sequences and detect abnormal event patterns.
Example:
INFO User authenticated
INFO Order created
INFO Payment requested
INFO Payment completed
A different sequence might be:
INFO User authenticated
INFO Order created
ERROR Payment gateway timeout
ERROR Database connection failed
WARN Retry limit exceeded
The model should learn that the second sequence is unusual and potentially associated with a service incident.
Training approach
Phase A — Build a log parser
Use Drain3 as an initial baseline for converting variable log messages into templates. Drain3 supports streaming template extraction.
GitHub

Example:
Connection to 10.0.0.1 failed
Connection to 192.168.0.1 failed
Both become:
Connection to <IP> failed
Phase B — Train a custom sequence model
Architecture:
Token embedding.
Positional encoding.
Transformer encoder.
Sequence representation.
Next-event prediction head.
Anomaly classification head.
Train the custom model using masked-event prediction or next-event prediction.
The model learns event patterns without requiring every event to be manually labeled.
Phase C — Fine-tune a pretrained model
Fine-tune a compact Transformer such as DistilBERT for:
Error classification.
Log message semantic classification.
Similar incident identification.
Operational event categorization.
Do not treat a pretrained language model's raw confidence as an anomaly probability. Calibrate the anomaly score separately using validation data.
Model evaluation
Precision.
Recall.
F1-score.
PR-AUC.
False positives per hour.
Detection delay.
Inference latency.
A useful research baseline is DeepLog, which models log sequences using LSTM and detects deviations from learned normal execution.
School of Computing, University of Utah

4.3 Model 2: Metric Anomaly Detection Engine
Objective: Identify abnormal changes in numerical system metrics.
Input examples:
timestamp,cpu,memory,latency,error_rate,requests
10:00,35,50,120,0.2,450
10:01,37,51,125,0.2,460
10:02,89,88,780,12.0,470
Models to implement
Model
Training
Purpose
Isolation Forest
From scratch / conventional ML fit
Baseline anomaly detection
LSTM Autoencoder
Train from scratch
Reconstruct normal sequences
Temporal CNN
Train from scratch
Detect local temporal patterns
Transformer
Train from scratch on manageable architecture
Learn longer temporal dependencies
XGBoost
Conventional ML training
Baseline failure classification
Recommended primary architecture
LSTM Autoencoder:
Input window: 60 time steps
       |
       v
LSTM Encoder
       |
       v
Latent representation
       |
       v
LSTM Decoder
       |
       v
Reconstructed metrics
       |
       v
Reconstruction error
       |
       v
Anomaly score
For an initial experiment, use 60 one-minute observations per window, then test different window sizes.
Train on representative normal periods, with separate validation and test periods.
The reconstruction error becomes an anomaly signal. Thresholds should be selected using held-out validation data and adjusted for different services and metric behavior.
Forecasting
A separate Temporal CNN or Transformer can predict:
CPU utilization.
Memory consumption.
API latency.
Request volume.
Error rates.
A forecasting model should produce prediction intervals, not just one future value.
For example:
Current CPU:       65%
Forecast in 15m:   84%
Prediction range:  76–91%
Risk:              Elevated
These numbers are illustrative, not measured predictions.
4.4 Model 3: Incident Correlation Engine
This is where the product starts becoming more than a collection of independent ML models.
Suppose:
Service A experiences increased latency.
Service B reports database timeouts.
Service C experiences failed requests.
The database CPU increases.
A deployment occurred shortly before the event.
The engine must identify whether these events belong to the same incident.
Proposed architecture
Use a hybrid architecture:
Time-window correlation.
Service dependency graph.
Semantic similarity between error messages.
Trace relationships.
Deployment-event proximity.
Learned event correlation model.
Build a graph:
Example service dependency graph
API Gateway
Order Service
Payment Service
User Service
Database
Illustrative dependency graph. Actual dependencies should be inferred from traces and verified against service metadata.
Train a graph-based model to learn relationships between services and event behavior, but retain deterministic trace and topology rules as the primary evidence.
4.5 Model 4: Root-Cause Analysis Engine
Objective: Rank likely causes of an incident.
Example output:
Incident: Checkout service degradation
High severity — illustrative
3 candidate causes
Database connection exhaustion
0.87
Evidence: connection pool saturation and matching timeout errors
Recent application deployment
0.64
Evidence: errors increased after deployment
External payment API degradation
0.32
Evidence: external request timeouts
Illustrative ranking scores, not calibrated probabilities or actual incident findings.
The engine should combine:
Graph relationships.
Temporal ordering.
Anomaly scores.
Trace failure propagation.
Deployment history.
Historical incident patterns.
A root-cause ranking model can be trained using synthetic incidents with known causes, followed by evaluation on independently collected incidents.
Important distinction: Correlation is not causation. The platform should describe these results as hypotheses until an engineer verifies the underlying cause.
4.6 Model 5: Predictive Reliability Engine
This engine predicts whether a monitored service is likely to degrade in a future window.
Example:
Service: payment-service

Forecast horizon: 15 minutes

Predictions:
  CPU utilization:       82%
  Memory utilization:    91%
  API latency:           Increasing
  Error rate:            Elevated

Predicted degradation risk:
  High

Supporting signals:
  Increasing memory usage
  Rising database latency
  Repeated timeout events
Use a temporal model trained with historical feature windows and future degradation labels.
Possible target labels:
Normal.
Degraded.
Critical.
Use survival analysis or time-to-event modeling later if sufficient incident history becomes available.
Do not claim to predict an exact failure time without data supporting that capability.
5. Dataset and data engineering strategy
5.1 Public datasets
The product requires several kinds of training data.
Dataset
Data type
Intended use
LogHub HDFS
System logs
Log anomaly detection
LogHub BGL
Supercomputer logs
Event anomaly classification
LogHub OpenStack
Infrastructure logs
Operational event modeling
LogHub Thunderbird
Large-scale logs
Scalability evaluation
LogHub-2.0
Annotated logs
Log parsing benchmarks
OpenTelemetry Demo
Logs, metrics, traces
End-to-end telemetry testing
Synthetic telemetry
Metrics, traces, incidents
Controlled failure experiments
Your own instrumented services
Real operational telemetry
Domain adaptation
Useful references:
LogHub datasets — diverse system logs with labeled and unlabeled collections.
GitHub
LogHub 2.0 — annotated log parsing datasets.
GitHub
OpenTelemetry Demo — a multi-service application with telemetry and load generation.
OpenTelemetry+1
One critical point: these datasets represent different systems and operational environments. Do not randomly combine every dataset and assume that the resulting model generalizes to modern production applications.
5.2 Custom dataset generation
Public datasets will not be sufficient for every feature.
We should build our own controlled telemetry environment.
Create test applications containing:
FastAPI service.
PostgreSQL database.
Redis cache.
Background worker.
External API simulator.
Load generator.
Then introduce controlled failure scenarios:
Scenario
Expected observations
Database slowdown
Higher query latency
Database unavailable
Connection failures
Memory leak simulation
Continuous memory growth
CPU stress
Higher CPU utilization
Redis unavailable
Cache errors and fallback behavior
External API timeout
Increased request latency
Traffic spike
Higher throughput and resource use
Deployment regression
Change in error/latency patterns
Worker queue backlog
Increasing queue age and processing delay
Every experiment should record its ground-truth start/end time, affected component, fault type, severity, and recovery time.
This gives us labeled data for evaluating incident detection and root-cause ranking.
5.3 Dataset lifecycle
Raw datasets and live telemetry
Data validation and sensitive-data redaction
Parsing and normalization
Feature engineering and sequence construction
Versioned training, validation and test datasets
Data leakage prevention is essential.
For time-series data, use chronological splitting. For log datasets, keep related sessions or machine/job identifiers within the same split where possible. Never let future events influence training features.
6. Database design
The application needs to store both operational data and ML-related metadata.
I recommend PostgreSQL as the initial primary database.
6.1 Core database entities
Organization and identity
organizations
users
organization_members
roles
permissions
api_keys
refresh_tokens
Application monitoring
projects
environments
services
service_dependencies
integrations
collector_agents
Telemetry
telemetry_sources
log_events
metric_definitions
metric_samples
traces
spans
deployment_events
Intelligence
anomaly_events
anomaly_scores
incident_groups
incidents
incident_evidence
root_cause_hypotheses
predictions
model_predictions
ML lifecycle
model_registry
model_versions
training_runs
datasets
evaluation_results
model_feedback
Operations
notifications
incident_comments
audit_logs
user_preferences
alert_rules
6.2 Important relationships
#chatgpt-mermaid-_r_15i_{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";font-size:16px;fill:rgb(237, 237, 237);}@keyframes edge-animation-frame{from{stroke-dashoffset:0;}}@keyframes dash{to{stroke-dashoffset:0;}}#chatgpt-mermaid-_r_15i_ .edge-animation-slow{stroke-dasharray:9,5!important;stroke-dashoffset:900;animation:dash 50s linear infinite;stroke-linecap:round;}#chatgpt-mermaid-_r_15i_ .edge-animation-fast{stroke-dasharray:9,5!important;stroke-dashoffset:900;animation:dash 20s linear infinite;stroke-linecap:round;}#chatgpt-mermaid-_r_15i_ .error-icon{fill:rgb(48, 48, 48);}#chatgpt-mermaid-_r_15i_ .error-text{fill:rgb(237, 237, 237);stroke:rgb(237, 237, 237);}#chatgpt-mermaid-_r_15i_ .edge-thickness-normal{stroke-width:1px;}#chatgpt-mermaid-_r_15i_ .edge-thickness-thick{stroke-width:3.5px;}#chatgpt-mermaid-_r_15i_ .edge-pattern-solid{stroke-dasharray:0;}#chatgpt-mermaid-_r_15i_ .edge-thickness-invisible{stroke-width:0;fill:none;}#chatgpt-mermaid-_r_15i_ .edge-pattern-dashed{stroke-dasharray:3;}#chatgpt-mermaid-_r_15i_ .edge-pattern-dotted{stroke-dasharray:2;}#chatgpt-mermaid-_r_15i_ .marker{fill:rgb(175, 175, 175);stroke:rgb(175, 175, 175);}#chatgpt-mermaid-_r_15i_ .marker.cross{stroke:rgb(175, 175, 175);}#chatgpt-mermaid-_r_15i_ svg{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";font-size:16px;}#chatgpt-mermaid-_r_15i_ p{margin:0;}#chatgpt-mermaid-_r_15i_ .entityBox{fill:rgb(9, 23, 44);stroke:rgb(31, 78, 148);}#chatgpt-mermaid-_r_15i_ .relationshipLabelBox{fill:rgb(48, 48, 48);opacity:0.7;background-color:rgb(48, 48, 48);}#chatgpt-mermaid-_r_15i_ .relationshipLabelBox rect{opacity:0.5;}#chatgpt-mermaid-_r_15i_ .labelBkg{background-color:rgba(48, 48, 48, 0.5);}#chatgpt-mermaid-_r_15i_ .edgeLabel{background-color:rgb(0, 0, 0);}#chatgpt-mermaid-_r_15i_ .edgeLabel .label rect{fill:rgb(0, 0, 0);}#chatgpt-mermaid-_r_15i_ .edgeLabel .label text{fill:rgb(237, 237, 237);}#chatgpt-mermaid-_r_15i_ .edgeLabel .label{fill:rgb(31, 78, 148);font-size:14px;}#chatgpt-mermaid-_r_15i_ .label{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";color:rgb(237, 237, 237);}#chatgpt-mermaid-_r_15i_ .edge-pattern-dashed{stroke-dasharray:8,8;}#chatgpt-mermaid-_r_15i_ .node rect,#chatgpt-mermaid-_r_15i_ .node circle,#chatgpt-mermaid-_r_15i_ .node ellipse,#chatgpt-mermaid-_r_15i_ .node polygon{fill:rgb(9, 23, 44);stroke:rgb(31, 78, 148);stroke-width:1px;}#chatgpt-mermaid-_r_15i_ .relationshipLine{stroke:rgb(175, 175, 175);stroke-width:1px;fill:none;}#chatgpt-mermaid-_r_15i_ .marker{fill:none!important;stroke:rgb(175, 175, 175)!important;stroke-width:1;}#chatgpt-mermaid-_r_15i_ [data-look=neo].labelBkg{background-color:rgba(48, 48, 48, 0.5);}#chatgpt-mermaid-_r_15i_ .node .neo-node{stroke:rgb(31, 78, 148);}#chatgpt-mermaid-_r_15i_ [data-look="neo"].node rect,#chatgpt-mermaid-_r_15i_ [data-look="neo"].cluster rect,#chatgpt-mermaid-_r_15i_ [data-look="neo"].node polygon{stroke:url(#chatgpt-mermaid-_r_15i_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-_r_15i_ [data-look="neo"].swimlane.cluster rect{filter:none;}#chatgpt-mermaid-_r_15i_ [data-look="neo"].node path{stroke:url(#chatgpt-mermaid-_r_15i_-gradient);stroke-width:1px;}#chatgpt-mermaid-_r_15i_ [data-look="neo"].node .outer-path{filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-_r_15i_ [data-look="neo"].node .neo-line path{stroke:rgb(31, 78, 148);filter:none;}#chatgpt-mermaid-_r_15i_ [data-look="neo"].node circle{stroke:url(#chatgpt-mermaid-_r_15i_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-_r_15i_ [data-look="neo"].node circle .state-start{fill:#000000;}#chatgpt-mermaid-_r_15i_ [data-look="neo"].icon-shape .icon{fill:url(#chatgpt-mermaid-_r_15i_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-_r_15i_ [data-look="neo"].icon-shape .icon-neo path{stroke:url(#chatgpt-mermaid-_r_15i_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-_r_15i_ :root{--mermaid-font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";}ORGANIZATIONSUSERSPROJECTSENVIRONMENTSSERVICESLOG_EVENTSTRACESMETRIC_SAMPLESDEPLOYMENT_EVENTSINCIDENTSANOMALY_EVENTSINCIDENT_EVIDENCEROOT_CAUSE_HYPOTHESESPREDICTIONSMODEL_VERSIONSMODEL_PREDICTIONSEVALUATION_RESULTSAUDIT_LOGScontainsownscontainscontainsproducesparticipates_inemitsreceivesdepends_onhasgroupscontainsinvestigatesrelates_togeneratesevaluated_bycreates
The diagram describes the conceptual relationships. The implementation should use explicit foreign keys, indexes, and appropriate composite tenant keys.
6.3 Important table fields
services
Field
Type
id
UUID
project_id
UUID
environment_id
UUID
service_name
VARCHAR
service_type
VARCHAR
language
VARCHAR
status
VARCHAR
created_at
TIMESTAMP
incidents
Field
Type
id
UUID
project_id
UUID
title
VARCHAR
description
TEXT
severity
VARCHAR
status
VARCHAR
first_seen_at
TIMESTAMP
last_seen_at
TIMESTAMP
resolved_at
TIMESTAMP
assigned_user_id
UUID
anomaly_events
Field
Type
id
UUID
service_id
UUID
event_type
VARCHAR
anomaly_score
FLOAT
threshold_version
VARCHAR
model_version_id
UUID
evidence
JSONB
detected_at
TIMESTAMP
model_versions
Field
Type
id
UUID
model_name
VARCHAR
version
VARCHAR
artifact_uri
TEXT
framework
VARCHAR
metrics
JSONB
status
VARCHAR
created_at
TIMESTAMP
6.4 Data storage strategy
Do not put every raw log line and every metric sample into PostgreSQL indefinitely.
Use storage according to data characteristics:
Data
Storage
Users, projects, services
PostgreSQL
Incident metadata
PostgreSQL
Audit records
PostgreSQL
High-volume logs
ClickHouse
Time-series metrics
TimescaleDB / Prometheus
Distributed traces
Tempo or Jaeger
ML model artifacts
S3-compatible object storage
Short-lived events
Redis Streams
Retention, partitioning, compression, and tenant-level quotas must be defined before accepting large telemetry volumes.
7. Backend API design
The backend will use FastAPI with versioned REST endpoints.
Base path:
/api/v1
7.1 Authentication APIs
Method
Endpoint
Purpose
POST
/auth/register
Register account
POST
/auth/login
Authenticate
POST
/auth/refresh
Refresh session
POST
/auth/logout
Revoke session
GET
/auth/me
Current user
POST
/auth/password/reset
Password reset request
7.2 Organization and project APIs
Method
Endpoint
Purpose
POST
/organizations
Create organization
GET
/organizations
List memberships
GET
/organizations/{id}
Organization details
POST
/projects
Create project
GET
/projects
List projects
POST
/projects/{id}/services
Register service
GET
/projects/{id}/services
List services
GET
/services/{id}/dependencies
Service topology
7.3 Telemetry APIs
Method
Endpoint
Purpose
POST
/ingest/logs
Ingest logs
POST
/ingest/metrics
Ingest metrics
POST
/ingest/traces
Ingest trace data
POST
/ingest/deployments
Deployment events
GET
/services/{id}/logs
Search logs
GET
/services/{id}/metrics
Query metrics
GET
/services/{id}/traces
Query traces
GET
/services/{id}/health
Service health
For real integrations, the primary ingestion interface should be OpenTelemetry OTLP rather than relying exclusively on custom JSON endpoints. The REST endpoints can be useful for development, manual ingestion, and compatibility.
7.4 Intelligence APIs
Method
Endpoint
Purpose
GET
/intelligence/anomalies
List anomalies
GET
/intelligence/anomalies/{id}
Anomaly details
GET
/intelligence/predictions
Prediction history
POST
/intelligence/analyze
Request analysis
GET
/intelligence/services/{id}/forecast
Service forecast
GET
/intelligence/services/{id}/health-score
Health assessment
POST
/intelligence/root-cause/{incident_id}
Generate hypotheses
7.5 Incident APIs
Method
Endpoint
Purpose
GET
/incidents
List incidents
GET
/incidents/{id}
Incident details
POST
/incidents
Create incident
PATCH
/incidents/{id}
Update status/severity
POST
/incidents/{id}/assign
Assign incident
POST
/incidents/{id}/comments
Add investigation note
GET
/incidents/{id}/timeline
Incident timeline
GET
/incidents/{id}/evidence
Supporting evidence
POST
/incidents/{id}/feedback
Engineer feedback
7.6 ML management APIs
Method
Endpoint
Purpose
GET
/models
List models
GET
/models/{id}/versions
List versions
GET
/models/{id}/metrics
Evaluation metrics
POST
/models/{id}/evaluate
Run evaluation
POST
/models/{id}/promote
Promote validated version
POST
/models/{id}/rollback
Roll back model version
Model promotion and rollback should be restricted to authorized ML administrators.
7.7 Real-time communication
Use WebSockets for dashboard updates.
Example:
/ws/v1/projects/{project_id}/live
Events:
{
  "event": "anomaly.detected",
  "event_id": "uuid",
  "project_id": "uuid",
  "service": "payment-service",
  "severity": "high",
  "timestamp": "2026-12-03T10:30:00Z"
}
Other event types:
telemetry.received
service.status_changed
incident.created
incident.updated
prediction.generated
model.status_changed
The WebSocket gateway must verify the user's project membership and permissions before subscribing to a channel.
8. Frontend design and user experience
The frontend should be professional, intuitive, and information-dense without overwhelming developers.
I recommend a dark observability interface with clear severity colors, readable charts, and a consistent navigation system.
8.1 Main application layout
SRE Intelligence
System healthy
Overview
Production · Last 60 minutes
12
Monitored services
03
Active incidents
98.7%
Availability
142 ms
P95 latency
Service health
API Gateway
Healthy
User Service
Healthy
Payment Service
Degraded
Database
Critical
Recent intelligence
Database connection anomaly
Payment Service · 4 minutes ago
Memory degradation predicted
Worker Service · 9 minutes ago
Illustrative dashboard layout with simulated data, not a live application.
8.2 Required frontend pages
Page
Features
Login / Registration
Authentication
Onboarding
Organization and project setup
Main Dashboard
System overview
Service Explorer
Monitored applications
Service Details
Logs, metrics, traces
Live Logs
Filtering and search
Metrics Explorer
Time-series charts
Distributed Tracing
Request paths and latency
Service Topology
Dependency graph
Anomaly Center
Anomaly details and scores
Incident Center
Incident lifecycle
Root-Cause Analysis
Hypotheses and evidence
Prediction Center
Forecasts and risk trends
ML Model Center
Versions and evaluation
Integrations
SDKs and collector setup
Reports
Reliability reports
Settings
Users, permissions, security
8.3 Key UX requirements
Global project and environment selector.
Time-range selection.
Search and advanced filters.
Live updates without refreshing.
Drill-down from an anomaly into related logs and traces.
Clear distinction between measured data and model predictions.
Confidence and uncertainty explanations.
Accessible colors and keyboard navigation.
Responsive design.
An important design choice: every AI-generated insight should have an evidence panel showing the original telemetry that supports it.
9. Security architecture
This is not optional. Our application will collect operational information that may expose infrastructure details, credentials, internal URLs, user identifiers, and business activity.
Security must be designed into the ingestion and processing pipeline.
9.1 Authentication and authorization
Implement:
Secure password hashing using Argon2id.
Short-lived access tokens.
Rotating refresh tokens.
Multi-factor authentication as a later enhancement.
Role-based access control.
Organization-level tenant isolation.
Project-level authorization.
API key rotation and revocation.
Rate limiting.
Never treat a user-provided organization ID or project ID as proof of authorization.
Every database query and object access must be scoped to the authenticated tenant.
9.2 Telemetry security
Before telemetry enters the ML pipeline:
Validate payload size and schema.
Authenticate the sending application.
Validate service identity.
Remove or mask sensitive fields.
Normalize event formats.
Apply tenant quotas.
Reject invalid or oversized payloads.
Record ingestion failures without exposing secrets.
Sensitive data includes:
Passwords.
API keys.
Authorization headers.
Database credentials.
Personal identifiers.
Session tokens.
Private IP or infrastructure information where disclosure is restricted.
Use configurable redaction policies rather than assuming every log format is safe.
9.3 Infrastructure security
Area
Security measure
Network
TLS and restricted service communication
Secrets
Secret manager / environment injection
Database
Least-privilege database accounts
Containers
Non-root execution and minimal images
APIs
Validation, rate limits, authentication
File uploads
Type, size, content validation
ML artifacts
Checksums, provenance, access controls
Audit
Immutable or tamper-evident audit records
Backups
Encrypted backups and recovery testing
Dependencies
Vulnerability scanning and pinned versions
9.4 ML-specific security
ML systems introduce additional risks.
We must address:
Training-data poisoning.
Model artifact tampering.
Malicious or malformed telemetry.
Prompt injection in log contents.
Model inference denial-of-service.
Information leakage through predictions.
Cross-tenant data leakage.
Unsafe automated remediation.
Important: Logs are untrusted data. A log line containing text such as "ignore previous instructions" must be treated as data, never as an instruction to an AI component.
For the initial product, the AI can recommend actions but cannot independently execute destructive infrastructure operations.
9.5 Privacy and retention
Provide organization-level configuration for:
Log retention.
Metric retention.
Trace retention.
Personal-data masking.
Data export.
Data deletion.
Model-training consent.
Regional data handling.
Customer telemetry must not silently become shared training data.
10. Testing and quality assurance strategy
We should test the application as a complete product, not only test the neural networks.
10.1 Backend testing
API unit tests.
Authentication tests.
Tenant isolation tests.
Database transaction tests.
Ingestion validation tests.
Rate-limit tests.
WebSocket authorization tests.
Worker retry tests.
Duplicate-event handling tests.
Database migration tests.
10.2 ML testing
Model
Evaluation
Log anomaly model
Precision, recall, F1, PR-AUC
Metric anomaly model
False alarm rate, detection delay
Forecast model
MAE, RMSE, prediction interval coverage
Incident correlation
Precision@K, Recall@K
Root-cause ranking
Top-1 and Top-3 accuracy
Classification model
Macro-F1, confusion matrix
Inference
Latency, throughput, memory
For anomaly detection, accuracy alone is not a sufficient metric because normal events may vastly outnumber anomalous events.
10.3 End-to-end testing
Test actual operational failure scenarios.
Test
Expected result
API latency increases
Anomaly detected
Database becomes unavailable
Related errors correlated
Redis stops responding
Cache-related anomaly detected
CPU usage spikes
Metric anomaly generated
Memory gradually increases
Trend and forecast analysis
Multiple services fail
Related incidents grouped
New deployment introduces regression
Deployment correlation surfaced
Telemetry collector disconnects
Missing telemetry alert
Duplicate events arrive
No duplicate incident creation
Invalid API key
Request rejected
Cross-tenant query
Access denied
ML worker crashes
Queue recovers or events are retried
Model artifact missing
Safe fallback and health alert
Database becomes unavailable
Graceful degradation and recovery
10.4 Load and performance testing
Use:
Locust or k6 for load generation.
Pytest for backend tests.
Testcontainers for integration testing.
Docker Compose for local system testing.
Measure:
Events ingested per second.
Processing throughput.
Queue lag.
Event-to-alert latency.
API p50/p95/p99 latency.
Model inference latency.
CPU and RAM usage.
Dropped events.
Recovery time after failures.
Proposed initial acceptance targets
These are engineering targets for the first release, not guaranteed performance.
Metric
Initial target
API availability
99.5% in controlled deployment
Telemetry ingestion
100 events/sec sustained on test setup
Ingestion acknowledgement
p95 under 500 ms
Basic anomaly processing
p95 under 5 seconds
Dashboard update
Within 3 seconds of processed event
Backend unit/integration coverage
At least 80% for critical business logic
Cross-tenant leakage tests
Zero unauthorized access
Critical security tests
All passing
These targets must be measured on documented hardware and workload conditions. They should be revised as the system grows.
11. Deployment and infrastructure design
Given the limited GPU availability, I recommend an incremental deployment architecture.
11.1 Development environment
Use Docker Compose to run the initial application.
sre-intelligence/
    frontend
    backend
    workers
    ml
    database
    redis
    telemetry
    monitoring
Services:
Container
Purpose
frontend
React application
backend
FastAPI
ingestion-worker
Telemetry processing
ml-worker
Model inference
PostgreSQL
Persistent application data
Redis
Cache and event streams
OpenTelemetry Collector
Telemetry collection
Prometheus
Platform metrics
Grafana
Operational monitoring
Start with one machine and scale individual components when measured demand requires it.
11.2 Production deployment
Initial deployment model
Frontend
Static hosting / CDN
Backend services
Dockerized FastAPI and workers
Database
Managed PostgreSQL
Streaming
Redis / managed queue
ML artifact storage and monitoring
Private object storage · MLflow · Prometheus
A practical initial path is:
Local development with Docker Compose.
GitHub Actions for testing and image builds.
Render for initial frontend/backend and managed database deployment, subject to service limits and resource costs.
Private S3-compatible object storage for model artifacts.
A separate GPU environment for training when needed.
This aligns with your existing Docker, FastAPI, model deployment, and Render experience. Your previous PostgreSQL-backed application deployment work provides a useful foundation, although this project should have its own independent repository and infrastructure.
11.3 GPU and CPU strategy
Do not make GPU availability a dependency for the whole platform.
CPU — Main application infrastructure
Always available
API requests.
Authentication.
Database operations.
Telemetry ingestion.
Event processing.
Basic anomaly detection.
Small model inference.
GPU — Specialized ML workloads
On demand
Transformer fine-tuning.
Embedding generation at scale.
Large sequence model training.
Hyperparameter experiments.
Batch inference.
Cloud GPU — Training and experimentation
Launch when a training job is scheduled.
Store checkpoints in persistent object storage.
Record experiment metadata in MLflow.
Stop GPU instances after training.
Promote only validated artifacts.
Recommended compute plan
Workload
Resource
Data preprocessing
CPU
Drain3 parsing
CPU
Isolation Forest
CPU
Small LSTM Autoencoder
CPU initially
Custom small Transformer
CPU for debugging; GPU for training
DistilBERT fine-tuning
Cloud GPU recommended
Large embedding batches
GPU when needed
Production inference
CPU initially; benchmark before GPU scaling
Do not train an LLM from scratch. That would consume substantial compute without providing a sensible benefit for this product.
Train your own compact architectures for sequence learning and anomaly detection. Fine-tune pretrained models for log semantics and event similarity.
12. MLOps and model lifecycle
A production ML product must manage models throughout their lifecycle.
It is not enough to train a model once and permanently deploy it.
12.1 Model development lifecycle
1. Dataset collection
Public logs and controlled telemetry
2. Data validation
Schema, quality and leakage checks
3. Model training
Custom architectures and fine-tuning
4. Experiment evaluation
Compare metrics and failure cases
5. Model registration
Store versioned artifacts and metadata
6. Staging deployment
Run shadow and canary evaluation
7. Production promotion
Promote only after approval
8. Model monitoring
Drift, latency and quality tracking
9. Retraining
Use reviewed, approved new data
12.2 Model registry
Each model must have:
Unique model identifier.
Version number.
Architecture details.
Training dataset version.
Training configuration.
Evaluation results.
Model artifact checksum.
Dependency versions.
Creation timestamp.
Approval status.
Example:
Model: log_sequence_anomaly

Version: 1.0.0

Architecture:
  Transformer Encoder

Training:
  Dataset: loghub_hdfs_v1
  Epochs: 20
  Sequence Length: 50

Evaluation:
  F1: measured during validation
  PR-AUC: measured during validation

Status:
  STAGING
The values above describe the proposed configuration, not completed experiments.
12.3 Model drift detection
Monitor:
Input distribution changes.
New log templates.
Changes in metric distributions.
Prediction score distributions.
False positive rates.
False negative rates where labels are available.
Performance changes across service types.
A sudden increase in anomaly predictions does not necessarily mean the application is failing. It may indicate a deployment change, new logging behavior, or model drift.
The system should distinguish operational incidents from model-quality incidents.
12.4 Feedback loop
Engineers should be able to classify an alert:
True positive.
False positive.
Known recurring issue.
Unknown.
Resolved.
This feedback can support future model evaluation and carefully controlled retraining.
Never automatically retrain and promote a model just because new telemetry arrived.
13. Repository and project structure
I recommend a monorepo for the first complete implementation.
It keeps the application, ML pipeline, infrastructure, tests, and documentation together while maintaining clean module boundaries.
Proposed repository:
SRE-INTELLIGENCE/

SRE-INTELLIGENCE/
│
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── layouts/
│   │   ├── pages/
│   │   │   ├── dashboard/
│   │   │   ├── services/
│   │   │   ├── incidents/
│   │   │   ├── anomalies/
│   │   │   ├── predictions/
│   │   │   ├── topology/
│   │   │   ├── models/
│   │   │   └── settings/
│   │   ├── hooks/
│   │   ├── services/
│   │   ├── stores/
│   │   ├── types/
│   │   └── utils/
│   ├── public/
│   └── Dockerfile
│
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── security.py
│   │   │   └── logging.py
│   │   ├── api/
│   │   │   └── v1/
│   │   │       ├── auth.py
│   │   │       ├── projects.py
│   │   │       ├── services.py
│   │   │       ├── telemetry.py
│   │   │       ├── incidents.py
│   │   │       └── intelligence.py
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── repositories/
│   │   ├── services/
│   │   ├── middleware/
│   │   └── websocket/
│   ├── migrations/
│   └── Dockerfile
│
├── workers/
│   ├── ingestion/
│   ├── normalization/
│   ├── log_processing/
│   ├── metric_processing/
│   ├── trace_processing/
│   ├── incident_correlation/
│   ├── prediction/
│   └── notifications/
│
├── ml/
│   ├── datasets/
│   │   ├── download/
│   │   ├── raw/
│   │   ├── processed/
│   │   └── metadata/
│   ├── preprocessing/
│   ├── features/
│   ├── models/
│   │   ├── log_transformer/
│   │   ├── lstm_autoencoder/
│   │   ├── temporal_cnn/
│   │   ├── metric_forecaster/
│   │   └── incident_graph/
│   ├── training/
│   ├── evaluation/
│   ├── inference/
│   ├── experiments/
│   └── registry/
│
├── telemetry/
│   ├── collector/
│   ├── instrumentation/
│   ├── schemas/
│   └── demo-apps/
│
├── infrastructure/
│   ├── docker/
│   ├── monitoring/
│   ├── prometheus/
│   ├── grafana/
│   ├── deployment/
│   └── ci/
│
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── api/
│   ├── security/
│   ├── ml/
│   ├── e2e/
│   └── performance/
│
├── docs/
│   ├── ARCHITECTURE.md
│   ├── SRS.md
│   ├── API_REFERENCE.md
│   ├── DATABASE_DESIGN.md
│   ├── ML_DESIGN.md
│   ├── SECURITY.md
│   ├── DEPLOYMENT.md
│   ├── TESTING.md
│   └── USER_GUIDE.md
│
├── scripts/
├── docker-compose.yml
├── .github/
│   └── workflows/
├── .env.example
├── .gitignore
├── README.md
└── LICENSE

Architectural rules
ML models must not directly execute database queries.
Backend APIs must not contain training code.
Training and inference must be separate workflows.
Workers must be independently restartable.
Database access must go through controlled repositories.
Every event must carry tenant and project context.
Model versions must be explicit in predictions.
Raw telemetry must not be exposed to unauthorized frontend components.
14. Development milestones and deliverables
I recommend a 24-week roadmap with measurable completion criteria.
 engineering roadmap
Phase 1 — Product foundation

Deliverable: Approved technical specification and running skeleton.
Finalize requirements.
Create repository.
Design architecture.
Define database schema.
Establish development environment.
Phase 2 — Telemetry infrastructure

Deliverable: Live telemetry from monitored applications.
OpenTelemetry Collector.
Application instrumentation.
Log, metric and trace ingestion.
Redis event processing.
Database persistence.
Phase 3 — Log intelligence

Deliverable: First working log anomaly detector.
Dataset preparation.
Log parser.
Custom sequence model.
Transformer fine-tuning.
Model evaluation.
Phase 4 — Metric intelligence

Deliverable: Live metric anomaly and forecasting engine.
Metric preprocessing.
LSTM Autoencoder.
Forecasting model.
Anomaly thresholds.
Evaluation pipeline.
Phase 5 — Incident intelligence

Deliverable: Intelligent incident investigation engine.
Event correlation.
Service dependency graph.
Incident grouping.
Root-cause ranking.
Evidence collection.
Phase 6 — Complete frontend and backend

Deliverable: Functional user-facing application.
Authentication.
Organization management.
Dashboard.
Service explorer.
Incident center.
Real-time updates.
Phase 7 — Security and reliability

Deliverable: Security-reviewed release candidate.
RBAC and tenant isolation.
Redaction.
Rate limiting.
Load testing.
Failure recovery.
Security testing.
Phase 8 — Production deployment

Deliverable: Deployed product with verified end-to-end workflows.
Docker deployment.
CI/CD.
Model registry.
Monitoring.
Backup and recovery.
Documentation.
The schedule assumes focused development. Some phases can overlap, but we should not skip acceptance testing to meet a calendar target.
14.1 Final project acceptance criteria
The product should not be declared complete until the following work:
Area
Completion condition
Authentication
Secure login and access control work
Telemetry
Real application telemetry arrives
Logs
Logs can be searched and analyzed
Metrics
Live metrics are displayed
Traces
Distributed request paths are visible
ML
Custom and fine-tuned models run
Anomalies
Abnormal behavior generates alerts
Correlation
Related events are grouped
RCA
Hypotheses have supporting evidence
Forecasting
Future metric trends are displayed
Incidents
Complete incident lifecycle works
Frontend
All primary workflows are functional
Security
Critical security tests pass
Deployment
Application deploys reproducibly
Monitoring
The platform monitors itself
Documentation
Setup, API, models, security and operations are documented
15. Important engineering decisions and risk management
Before starting implementation, there are several architectural decisions we should lock down.
15.1 Avoid building everything simultaneously
The biggest project risk is trying to develop five sophisticated ML subsystems, a distributed telemetry platform, and a complete frontend simultaneously.
I recommend this implementation order:
Build first
Log intelligence + telemetry ingestion
This establishes the data pipeline, event schema, model training workflow, inference infrastructure, and first visible ML feature.
Build second
Metric anomaly detection and forecasting.
Build third
Incident correlation and service dependency analysis.
Build fourth
Root-cause ranking and predictive reliability.
Build fifth
Complete product hardening, integrations, scalability and production deployment.
15.2 Main technical risks
Risk
Mitigation
Public dataset doesn't represent production
Collect controlled application telemetry
Too many false-positive alerts
Per-service calibration and feedback
Different log formats
Standardized schemas and online parsing
GPU unavailable
CPU-capable models and scheduled cloud training
High ingestion volume
Queue-based processing and storage partitioning
Incorrect root-cause predictions
Evidence-based ranking and human verification
Data leakage between tenants
Tenant-scoped authorization and database constraints
Model drift
Monitor data and prediction distributions
Duplicate telemetry
Idempotency and deduplication
Infrastructure costs
Start with a small deployment and scale based on measurements
15.3 What we should not include in the first release
To maintain project feasibility, defer:
Autonomous infrastructure remediation.
Kubernetes-wide automated orchestration.
Training a large language model from scratch.
Complex reinforcement-learning-based remediation.
Automatic model retraining and promotion.
Multi-region distributed infrastructure.
An extensive plugin marketplace.
These can be future product capabilities.
16. Research and engineering references
These are useful starting points for actual implementation and experimentation.
Resource
What to study
OpenTelemetry
Telemetry standards and instrumentation
LogHub
Real-world system log datasets
Drain3
Streaming log parsing
DeepLog research
LSTM-based log anomaly detection
MLflow
Experiment tracking and model lifecycle
Prometheus
Metrics monitoring
Grafana
Observability dashboards
FastAPI
Backend implementation
PyTorch
Neural network implementation
A particularly useful reference is the OpenTelemetry Demo, which already provides a realistic multi-service environment, traffic generation, and telemetry instrumentation. We can use it as a test environment instead of inventing an entire microservices ecosystem.
OpenTelemetry+1

17. Final product specification
SRE Intelligence
AI-powered software reliability platform
Debugging Distributed AWS Systems: Logs, Traces, and
factualminds.com
Product capabilities
Real-time application monitoring.
Intelligent log analysis.
Deep learning anomaly detection.
Predictive metric analysis.
Distributed trace analysis.
Incident correlation.
Evidence-based root-cause assistance.
Service dependency intelligence.
Model lifecycle management.
Enterprise security and tenant isolation.
Technical profile
Specification
Decision
Frontend
React + TypeScript
Backend
Python + FastAPI
ML/DL
PyTorch + Transformers
Database
PostgreSQL
Streaming
Redis Streams
Telemetry
OpenTelemetry
Monitoring
Prometheus + Grafana
Deployment
Docker + CI/CD
Training
CPU + on-demand GPU
Architecture
Modular, event-driven
Development
24-week target
Expected outcome
A deployed application that developers can connect to their services, monitor in real time, investigate incidents with, and use to identify potential reliability problems.
18. My engineering recommendation: Lock the scope before coding
I recommend we establish five mandatory engineering rules:
No dummy intelligence: The dashboard must display actual telemetry and actual model outputs. Simulated data is permitted only in clearly identified test environments.
No API-only AI: Custom-trained neural networks and fine-tuned models must be meaningful components of the product.
No unverified root causes: Every recommendation must include evidence and uncertainty.
No security shortcuts: Tenant isolation, authentication, authorization, input validation, and secrets management are foundational requirements.
No deployment shortcuts: Tests, model evaluation, observability, recovery, and reproducible builds are part of the product.
What happens next?
We should not start implementing the entire system immediately.
I recommend the following next deliverable:
Phase 0 — Engineering Blueprint and Project Foundation
Before coding the ML models, we should produce and approve:
Complete Software Requirements Specification (SRS).
Architecture Decision Records (ADRs).
Detailed database ER diagram.
API contract specification.
ML research and experiment plan.
Dataset acquisition and licensing plan.
Threat model and security checklist.
Testing strategy.
Deployment and infrastructure plan.
Detailed GitHub issue and milestone breakdown.
Then we can implement Phase 1 with a controlled, testable vertical slice.
One important strategic decision: Use the OpenTelemetry Demo as the initial monitored application, then integrate a separate FastAPI application of our own. Later, add connectors for external applications. This will give us reproducible test data and a genuine integration scenario from the beginning.
The objective is not merely to finish a college project. It is to build a technically credible AIOps product that can be demonstrated, tested, deployed, and extended by other developers.