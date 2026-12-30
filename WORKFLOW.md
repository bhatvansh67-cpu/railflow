# RailLink AI — End-to-End Application Workflow

> AI-Powered Automatic Railway Maintenance Block Planning System.
> An engineer requests a maintenance block; a LangGraph-agent pipeline analyses
> the request against the live timetable, optimizes a block window with a
> deterministic CP-SAT solver + simulator, and hands an explained plan to an
> officer for approval. Once approved and sanctioned, the block is executed
> on-site by the engineer and tracked live through to completion.

---

## 1. Stack & Deployment

| Layer | Technology | Where it runs |
|---|---|---|
| Backend | FastAPI + SQLAlchemy + LangGraph + CP-SAT (OR-Tools) + Groq LLM + Tavily + FAISS + Python `threading` background runs | Render (Docker, long-running), SQLite on persistent `/data`, WebSockets on `/ws/{request_id}` |
| Frontend | React 18 + Vite + Tailwind, `useWebSocket` for live progress | Vercel |
| Database | SQLite (`DATABASE_URL=sqlite:///./railsync.db` locally, `/data/railsync.db` on Render) | Engine service only |

- Deployed backend: `https://railsync-tocw.onrender.com`
- Health check: `GET /api/health` → `{ "status": "ok", "demo_mode": false }`

---

## 2. Roles & Authentication (`app/auth/`)

Two roles, protected per-endpoint via `require_engineer` / `require_officer`
(HTTP `Authorization: Bearer <token>`; frontend keeps the token in
`localStorage['raillink_token']`).

| Role | Purpose | Demo login (seeded) |
|---|---|---|
| engineer | Creates & executes maintenance requests | `engineer@raillink.in` / `engineer123` (+ `engineer2@`, `engineer3@`) |
| officer | Reviews, approves/rejects plans, sanctions blocks, runs LiveOps | `officer@raillink.in` / `officer123` (+ `officer2@`) |

`POST /api/auth/login` →
`{ token, user: { id, name, email, role } }`.

---

## 3. High-Level Flow (Start → End)

```
 Landing (/)
   → /login
     → Engineer: /engineer  ────────────────────┐
     → Officer:  /officer      (review queue)   ├─ same data, different views
                                               │
 1. ENGINEER creates request  (POST /api/requests)           status: PENDING
 2. ENGINEER clicks "Analyze" (POST /api/requests/{id}/analyze)
                           status: AI_ANALYSIS
 3. AI workflow runs (background) → 21-stage graph
                           status: REPORT_READY        (or FAILED)
 4. OFFICER reviews full report (/officer/review/{id})
      ├─ APPROVE  → block_id assigned           status: APPROVED
      └─ REJECT   → auto-replan V+1 w/ feedback status: REPLANNING → REPORT_READY
 5. OFFICER sanctions the approved plan          status: SANCTIONED
      → block notice + caution order (Form T-409) generated
 6. ENGINEER executes on site
      checkin → activate (possession) → release → complete
                                                 status: COMPLETED
 7. LiveOps console simulates the network in real time and can
    trigger dynamic replans if a live train conflicts with a block.
```

Backend endpoints: `backend/app/api/` — `auth.py`, `requests.py`, `officer.py`,
`dashboard.py`, `execution.py`, `live.py`, `dev.py`.
Frontend routes: `frontend/src/App.tsx` — `/`, `/diagram`, `/login`, `/engineer`,
`/engineer/new`, `/engineer/request/:id`, `/officer`, `/officer/review/:id`, `/live`.

---

## 4. Data Model (`backend/app/models/models.py`)

- **User** — id, name, email, password_hash, role (engineer/officer).
- **Train** — seeded timetable corpus (number, name, type, priority, origin,
  destination, section, arrival/departure, average_speed).
- **MaintenanceRequest** — the request: engineer_id, department,
  maintenance_type, location, section, requested_date, preferred_start/end,
  duration_minutes, priority, description, work_type, track_no, equipment,
  crew_size, est_material_cost, weather_sensitive, special_instructions,
  request_metadata, **status**.
- **BlockPlan** — one plan version per request: version, proposed_date,
  start_time, end_time, duration_minutes, **score** (CP-SAT objective),
  risk_score, confidence, affected_trains, estimated_delay_minutes, **status**,
  block_id (e.g. `RS-BLK-2026-00001`), report_data (the full officer report).
- **AgentResult** — step log of the workflow per request/version
  (agent_name, output_data, reasoning_summary, status).
- **OfficerDecision** — approve/reject record incl. rejection_reason,
  suggested_change, avoid_time, additional_constraint.
- **AuditLog** — full audit trail (actor, action, details, timestamp).
- **BlockExecution** — live execution lifecycle per block (status,
  sanctioned_by/at, engineer_id, checkin_at, block_active_at, released_at,
  completed_at, block_notice, caution_order, notes).
- **LiveSimState** — LiveOps clock (sim_date, sim_minutes, speed, running).

---

## 5. Step A — Engineer creates a request

1. `/engineer/new` → multi-field wizard (`EngineerRequestForm.tsx`)
   (department, maintenance_type, location, section, date, preferred start/end,
   duration, priority, description, work type, track no., equipment, crew,
   estimated cost, weather-sensitive flag, special instructions).
2. `POST /api/requests` (`requests.py:create_request`) persists the row with
   `status="PENDING"` and writes `AuditLog(action=REQUEST_SUBMITTED)`.
3. Engineer dashboard (`/api/dashboard/engineer`) shows stats + recent requests.
   No plan exists yet (`current_version: 0`).

## Step B — Engineer triggers AI analysis

`POST /api/requests/{id}/analyze` (`requests.py:analyze_request`):

- Request status → `AI_ANALYSIS`.
- `plan_version = max(existing versions) + 1`.
- Pulls the full train corpus + optional officer feedback from the previous
  rejection (rejection_reason, preferred_time, avoid_time, additional_constraint).
- Starts a **background thread** that calls `run_workflow(...)` and, when done,
  persists `AgentResult`s, a `BlockPlan` (`status=PENDING_REVIEW`, report_data),
  sets request status → `REPORT_READY` (or `FAILED`), and emits WebSocket events.
- Frontend `/engineer/request/:id` (`AIProcessing.tsx`) opens
  `ws://<host>/ws/{request_id}` and replays the agent steps live
  (skeleton shimmer while loading).

---

## 6. Step C — The AI Planning Pipeline (LangGraph)

Defined in `backend/app/graph/workflow.py`. Built with `StateGraph`; the exact
node order is also mirrored visually by `frontend/src/lib/workflowTopology.ts`
(21 stages / 7 bands) used by `AgentWorkflowDemo.tsx` (landing animation),
`AgentGraph.tsx` (live tracking), and `WorkflowDiagram.tsx` (printable).

> **Architecture rule:** LLMs (Groq) *propose and interpret*; deterministic
> engines (CP-SAT, simulator, route optimizer, validators, hard-conflict gate)
> *decide*. Decision Fusion is **advisory** and can never change a CP-SAT result.

```
 [PENDING] validate
        ▼ (parallel fan-out)
 maintenance ─┐
 traffic     ─┼─► merge ─► historical ─► rag ─► web_research ─► evidence
 priority    ─┘              (Tavily, advisory only)
        ▼
 candidate (LLM proposes windows)                    ◄── retry loop ──┐
        ▼                                                            │
 cp_sat (deterministic pick) ──► simulate (deterministic)           │
        ▼                                                            │
 routing (LLM proposes) ──► route_opt (deterministic) ──► gate ◄────┘
                                                        │  (hard-conflict:
        ▼                                               │   add AVOID_WINDOW,
 validate_constraints ◄──────────────────────────────────┘   ≤ max_retries=3;
        ▼                                                     else FAILED)
 risk ─► decision_fusion (advisory) ─► report ─► REPORT_READY / PENDING_REVIEW
```

### The 21 stages by phase (band)

**g0 — Intake**
1. `request_received` — workflow starts for `MR-{id}` V{plan_version}.
2. `data_validation` — required fields + duration rules (30–480 min). Fail → FAILED.

**g1 — Perception (parallel)**
3–5. `maintenance_agent` / `traffic_agent` / `priority_agent` run **in parallel**
   (dynamic `Send` fan-out). Maintenance requirements, timetable conflict
   screening, priority/urgency assessment.
6. `merge` — single writer rejoins the branches and records their steps.

> The landing page demo (`AgentWorkflowDemo`) animates these three in parallel,
> then the rest sequentially.

**g2 — Evidence**
7. `historical_agent` — similar past cases from the knowledge base.
8. `rag_retrieval` — FAISS policy/RAG search (`k=3`).
9. `web_research` — Tavily web search (**evidence only**, never mutates the plan).
10. `evidence_validation` — validates sources; missing/empty → continues on
    internal RAG/historical evidence.

**g3 — Optimization**
11. `candidate_generation` (LLM) — proposes candidate block windows, honoring
    any officer avoid-windows / replay constraints.
12. `cp_sat_optimization` (deterministic OR-Tools) — picks the best-feasible
    window by objective score. Infeasible → FAILED.
13. `simulation` (deterministic) — simulates every train crossing the window:
    affected count, total/max delay, rerouted/held.

**g4 — Routing**
14. `routing_analysis` (LLM) — proposes per-train regulation/diversion actions.
15. `route_optimization` (deterministic) — decides feasible actions
    (e.g. Yerwada diversion `ALT-SK-1`).
16. `hard_conflict_gate` — if a premium train (Rajdhani/Shatabdi/Vande Bharat)
    would be delayed > 10 min, an `AVOID_WINDOW` constraint is added and the
    graph **loops back to `candidate`** (auto-replan), bounded by
    `MAX_RETRIES` (`RAILS_MAX_RETRIES`, default 3); exceeded → FAILED.

**g5 — Compliance**
17. `constraint_validation` — deterministic compliance checks (premium delay
    limits, duration, preferred window, officer feedback, avoid windows).
    Invalid → loop back to `candidate` (≤ max_retries) else FAILED.
18. `risk_compliance` — risk_level / risk_score + mitigations.
19. `decision_fusion` (advisory) — `RECOMMEND_APPROVE / REVIEW / REJECT` +
    confidence; **never overrides CP-SAT**.

**g6 — Delivery**
20. `report_generation` — builds the full officer report
    (static, deterministic text; every figure comes from real workflow output).
21. `workflow_failed` — only on the fail path.

`node_report` emits `plan_pending_review` and the request becomes
**`REPORT_READY`** with `BlockPlan.status = PENDING_REVIEW`.

---

## 7. Step D — Officer review (approve / reject / replan)

Officer dashboard `/officer` (`/api/officer/pending`) lists statuses
`REPORT_READY`, `AWAITING_OFFICER`, `REPLANNING` with stats (pending approvals,
high risk, replanning, approved today, published).

`/officer/review/{id}` (`OfficerReview.tsx` + `OfficerReport.tsx`) renders the
11-section deterministic report:
executive summary (incl. downtime & daily availability), selection rationale,
train-by-train impact, **asset uptime & downtime impact** (blocked window =
downtime, corridor availability on daily/weekly/monthly horizons, throughput
loss during downtime, and conditions to restore uptime), alternative windows
(with why each was rejected), routing alternatives, constraints, safety & risk,
evidence & sources, AI agent findings, final decision
(benefits, residual risks, mitigations, conditions).

### Approve — `POST /api/plans/{plan_id}/approve` (`officer.py`)
- Plan → `APPROVED`; `block_id = RS-BLK-2026-{count:05d}`; request → `APPROVED`.
- Records `OfficerDecision(APPROVED)` + `AuditLog(PLAN_APPROVED)`.
- WebSocket event `plan_approved`.

### Reject — `POST /api/plans/{plan_id}/reject`
- Requires a rejection_reason (400 otherwise).
- Plan → `REJECTED`; request → `REPLANNING`.
- Records `OfficerDecision(REJECTED)` with feedback
  (rejection_reason, suggested_change/preferred_time, avoid_time,
  additional_constraint).
- Auto-launches **`_launch_replan`**: new version `V+1` runs the whole graph in
  a background thread with the officer feedback converted into structured
  constraints (`structured_constraints_from_feedback`), streaming
  `agent_progress` on the WebSocket.
- Events: `plan_rejected`, then `replanning_completed` /
  `plan_pending_review` / `report_ready` when V+1 lands → back to `REPORT_READY`.

### Manual replan — `POST /api/plans/{plan_id}/replan`
- Flags request `REPLANNING` and runs the same background replan (no feedback).

Each request keeps a **versioned history**
(`/api/requests/{id}/history`, `VersionHistory.tsx`): all plan versions +
audit trail.

---

## 8. Step E — Sanction & Execution (`app/api/execution.py`)

Lifecycle: `SANCTIONED → IN_POSITION → BLOCK_ACTIVE → RELEASED → COMPLETED`.

1. **Sanction** `POST /api/execution/plans/{plan_id}/sanction` *(officer)*
   - Creates `BlockExecution`, status `SANCTIONED`, request → `SANCTIONED`.
   - Generates artifacts (`app/services/block_notice.py`): the **Rail Block
     Permission / Written Permission Notice** and **Caution Order (Form T-409)**
     with protection arrangements per maintenance type.
   - Event `block_sanctioned`.
2. **Check-in** `.../checkin` *(engineer)* — status `IN_POSITION`,
   records `engineer_id` + `checkin_at`. Event `block_checkin`.
3. **Activate** `.../activate` *(engineer)* — status `BLOCK_ACTIVE`
   (track possession taken; `block_active_at`). Event `block_active`.
4. **Release** `.../release` *(engineer)* — `RELEASED` (`released_at`).
   Event `block_released`.
5. **Complete** `.../complete` *(engineer)* — `COMPLETED` (`completed_at`);
   request also → `COMPLETED`. Event `block_completed`.

Each step writes an `AuditLog` (BLOCK_SANCTIONED, ENGINEER_CHECKIN,
BLOCK_ACTIVE, BLOCK_RELEASED, BLOCK_COMPLETED).
`GET /api/execution/plans/{plan_id}` returns the full execution state incl.
notice + caution order.

---

## 9. Step F — LiveOps (`app/api/live.py`, `/live` page)

A simulated operations console ("Rail Network Control") that runs the network
clock in real time:

- `GET /api/live/state` — snapshot of simulated time + running blocks
  (`app/services/live_sim.py`).
- `POST /api/live/speed` — clock speed; `POST /api/live/running` — pause/resume;
  `POST /api/live/jump` — fast-forward N minutes.
- `GET /api/live/weather` — live weather feed for the demo section.
- **`POST /api/live/dynamic-replan/{plan_id}`** *(officer)* — when a live train
  is projected to conflict with an approved block, this triggers a background
  replan to a new version with `avoid_time = <block window>`; the new compliant
  plan goes back to the officer for approval. Logs `DYNAMIC_REPLAN`.
- Blocks whose window matches the simulated clock advance through their
  execution status automatically.

---

## 10. WebSockets (`app/websocket/handler.py`, `/ws/{request_id}`)

Event stream per request (JSON `{event, data}`); Demo steps show these queues.
Events emitted:

- `agent_progress` (step / status / version / data) — live AI progress
- `agent_completed`
- `report_ready`, `plan_pending_review`
- `replanning_completed`
- `plan_approved`, `plan_rejected`
- `block_sanctioned`, `block_checkin`, `block_active`, `block_released`, `block_completed`

---

## 11. Status Lifecycle (single source of truth)

```
PENDING
  → AI_ANALYSIS (analyze requested)
      → REPORT_READY       (feasible plan, awaiting officer)   [BlockPlan: PENDING_REVIEW]
      → FAILED             (no feasible/compliant plan)
REPORT_READY
  → APPROVED               (officer approves)                  [BlockPlan: APPROVED, block_id]
  → REPLANNING             (officer rejects → auto V+1)        [BlockPlan: REJECTED]
      → REPORT_READY (new version) / FAILED
APPROVED
  → SANCTIONED             (block notice + caution order issued)
SANCTIONED
  → COMPLETED              (via IN_POSITION → BLOCK_ACTIVE → RELEASED → COMPLETED)
REPLANNING                 (manual replan or dynamic live replan)
```

Related statuses used by dashboards: `AWAITING_OFFICER`, `VALIDATING`,
`OPTIMIZING`, `SIMULATING`, `REJECTED`, `PUBLISHED`, `DRAFT`, `SUBMITTED`.

---

## 12. Demo Data & Seeding

Boot (`main.py` lifespan):

1. `init_db()`, then `scripts/seed_database.py:seed_all()`:
   - Creates the five users above only if none exist.
   - **Always** refreshes the `Train` corpus (~40 trains on the saturated
     Pune–Mumbai "Shivajinagar - Khadki" corridor + supporting sections).
2. If `SEED_DEMO_REQUESTS` ∈ {true, force}: a **background thread** runs
   `scripts/seed_demo_requests.py`, retrying up to 5 times with backoff
   (slow first Groq call on Render heals itself).
   - `seed_demo_requests(force=...)` runs the **real workflow** for 4 scenarios:
     1. `MR-1` Track Maintenance, Shivajinagar - Khadki (busy corridor; exercises
        hard-conflict auto-replan + Yerwada diversion proposals).
     2. `MR-2` Track Reconditioning, Pune - Lonavala (quiet section, zero impact).
     3. `MR-3` Signal Maintenance, Shivajinagar - Hadapsar (few trains held,
        no reroute).
     4. `MR-4` Bridge Inspection, Khadki - Dapodi (minor regulation / DELAY only,
        weather-sensitive).
   - Each results in `status=REPORT_READY` + a **genuine** `BlockPlan`
     (`PENDING_REVIEW`) and `AgentResult` rows — no hand-authored numbers.
   - `force=True` clears existing request tables first (never duplicates
     MR-1..MR-4). Policy `SEED_DEMO_REQUESTS=force` regenerates on every boot.
   - `POST /api/dev/reseed-demo` (`app/api/dev.py`) triggers the same force reseed
     on demand; gated by `X-Admin-Token` matching `DEV_ADMIN_TOKEN` (503 if unset).

> Note: users are only seeded when the `users` table is empty. After the
> RailSync→RailLink rename (emails → `@raillink.in`, localStorage keys →
> `raillink_*`), an existing DB needed a wipe + reseed; on Render, wipe the
> `/data` disk and redeploy to pick up the new emails.

---

## 13. Printable Diagram

`/diagram` (`WorkflowDiagram.tsx`) renders the entire 21-stage graph statically
(A4 print-friendly, print/PDF button) — useful for training/records. The route
is public. The animated version lives on the landing page (`AgentWorkflowDemo`),
and a live version tracks real runs (`AgentGraph`).

---

## 14. Key Design Guarantees

- **AI advises, math decides** — CP-SAT/simulator/optimizer/validators are
  authoritative; the LLM never changes a computed result.
- **Officers never approve unsafe plans** — hard-conflict gate auto-replans
  until compliant or fails.
- **Every number is grounded** — officer reports cite only real workflow
  outputs; no invented schedules/delays/risks.
- **Full audit trail & versioning** — every submission, step, decision, and
  execution transition is logged (`AuditLog`), plans are versioned, and
  rejections carry structured feedback into the next version.
- **Advisory fusion stays advisory** — `ai_advisory.note` reminds the UI that
  the AI can neither approve nor publish a block; approval is officer-only.