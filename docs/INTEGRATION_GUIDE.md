# Jarvis → `control room` repo: Integration Guide for Claude Code

**Source repository:** `hectorgarcia2428/projectjarvisUI` (this repo, "Jarvis")
**Target repository:** **`control room`**, the in-house control room repository (written below as "the control room repo")
**Audience:** Claude Code, working in the `control room` repo with Jarvis available as a second checkout, plus the engineer supervising it.

> **Naming:** in Jarvis, the first page/tab is now called **Inventory analysis** (file `control_room.tmpl.html`, tab `#inventory-analysis`; old `#control-room` links still work). "The control room repo" in this guide always means the in-house `control room` repository you are integrating into, not that page.

This guide is written to be followed in order. It separates what is **known** (Jarvis is fully specified below) from what is **unknown** (everything about the control room repo and the real business data). Every unknown is listed in the [Gap register](#3-gap-register) with an ID (`G-xx`). **Do not guess a gap's answer**: discover it from the control room repo, ask the human, or use the stated default and record that you did.

---

## 0. Rules for Claude Code (read first)

1. **Work on a branch in the control room repo**, e.g. `feature/jarvis-integration`. Never commit directly to the control room repo's default branch, never force-push, never rewrite the control room repo's history. Open a pull request per phase.
2. **Stop at every `🛑 STOP` marker** and wait for the human. These are decisions only the business can make (data, business rules, architecture).
3. **Jarvis's business rules R1–R19 are fixed** (Section 2.3). Port them exactly; do not "improve" a rule without approval. If the control room repo already has a conflicting rule, record it as a gap and stop.
4. **Parity first.** Before replacing any Jarvis behavior, the ported code must reproduce the golden outputs in Section 6 exactly.
5. **No real data in commits.** Real stock, prices, customer orders, supplier tracking numbers and CAD files stay out of git unless the control room repo's policy explicitly allows it (G-41). Use the `*.sample.*` files for tests.
6. **No secrets in code.** If an integration needs a key, use the control room repo's existing secret mechanism (G-40); never hard-code it.
7. **Write down what you find.** Phase 0 produces `docs/jarvis/DISCOVERY.md` in the control room repo; every later phase updates `docs/jarvis/GAPS.md` (copy of Section 3 with answers filled in).
8. **Prefer the control room repo's conventions** (language, framework, folder layout, lint/format, test runner, commit style, CLAUDE.md rules) over Jarvis's.

---

## 0.1 Required inputs: placeholders, estimates and data to bridge from the `control room` repo

Every delivery estimate Jarvis gives for a manufactured drone is the sum of four parts:

```
delivery date = now + queue wait + parts wait + line time + transit
                      (orders     (stock, POs,   (manufacturing   (shipping
                       ahead)      lead time)     analytics)        to customer)
```

Each term below depends on inputs that are **placeholders or estimates in Jarvis today**. Before any estimate can be trusted, each row must be either **entered manually** (business decision or fixed value) or **bridged** from the `control room` repo (read automatically from its data, especially its manufacturing analytics). Claude Code must not invent these values: in Phase 0, record for each row whether the control room repo already holds the data (table, file, API or service), and leave the rest for the human.

**Source key:** **Bridge** = should come from the control room repo automatically · **Manual** = a person enters or confirms it · **Bridge/Manual** = bridge it if the control room repo has it, otherwise enter it.

### A. Manufacturing analytics → line time (production line capacity)

This is the largest gap. Line time drives the queue, the to-do plan and every delivery date, and today it rests entirely on made-up minutes.

| # | Input | Jarvis today (placeholder) | Where it is set in Jarvis | Source | Feeds |
|---|---|---|---|---|---|
| A1 | **Build time per drone, per model** | Engine/control room: 10 min for every drone. To-do page: Marauder 10" 12, Marauder 7" 10, UI T100 14, UI ESAD 6 min | `production_minutes.*.build_per_unit` (record) · to-do `build` | **Bridge**: measured cycle times from manufacturing analytics | Line time, queue, to-do |
| A2 | **Flashing time** (firmware/config) | 15 min per batch of 25 (to-do only; not in engine) | to-do `flash` | **Bridge** | Line time, to-do |
| A3 | **Flight-test time** | Engine: 4 min per drone. To-do: 60 min per batch of 25 | `flight_test_per_unit` · to-do `test` | **Bridge** | Line time, to-do |
| A4 | **Packing / shipping prep** | 20 min per 50 drones (engine only) | `pack_per_50` | **Bridge** | Line time |
| A5 | Batch size for flashing and flight testing | 25 drones | to-do `batch` | Manual | To-do |
| A6 | Partial batches: full batch time or pro-rated | Full time | to-do toggle | Manual | To-do |
| A7 | Operation order (build → flash → test → pack) and whether steps run in parallel | Strictly one after another on one line | engine `shared_line`, to-do "batch flow" | Manual | Line time |
| A8 | **Headcount and stations** per operation, per shift | Not modeled (one line, one resource) | none (G-31) | **Bridge/Manual**: staffing data | Line time |
| A9 | **Build yield / scrap rate** per model | 100% (not modeled) | none (G-32) | **Bridge**: defect history | Parts need, line time |
| A10 | **Flight-test failure and rework rate / rework time** | 0% (not modeled) | none (G-32) | **Bridge** | Line time |
| A11 | Setup / changeover time between models | 0 | none (G-33) | **Bridge** | Line time |
| A12 | Machine or station downtime, weather limits on flight testing | Not modeled | none (G-33) | **Bridge/Manual** | Line time |
| A13 | **Live work-order progress** (built / flashed / tested per order) | Manual checkboxes in the to-do page, stored per browser | to-do `done` log | **Bridge**: production tracking | Queue, to-do, remaining time |
| A14 | Actual throughput per day (to check A1–A4) | Not captured | none (G-38) | **Bridge** | Calibration |
| A15 | Shift start and line hours per day | 8:00, 8 h | `shift_start_hour`, `line_hours_per_day` | **Bridge/Manual** | Calendar |
| A16 | Work days and **holidays** | Mon–Fri, no holidays | `work_days` | **Bridge/Manual** | Calendar |
| A17 | Planned overtime / short days | Per-day override in the to-do page only | to-do `over` | **Bridge/Manual** | Calendar, to-do |
| A18 | Shop time zone | `America/Chicago` (engine default); your devices show `America/Monterrey` | `--tz` | Manual (G-27) | Every date |

### B. Inventory and supply chain → parts wait

| # | Input | Jarvis today (placeholder) | Where it is set | Source | Feeds |
|---|---|---|---|---|---|
| B1 | **On-hand stock per part** | Sample counts for all 42 parts | `inventory.*.on_hand` | **Bridge**: stock records | Buildable, quotes, reorder |
| B2 | **Defective / quarantined stock per part** | Sample counts (0–5) | `inventory.*.defective` | **Bridge**: quality/defect data | Free stock |
| B3 | Stock held for orders / in work in progress | Calculated by Jarvis from the queue; WIP not modeled | derived | **Bridge** if tracked | Free stock |
| B4 | **Customer-supplied (consigned) parts**, kept separate per customer | Not modeled; would be counted as company stock | none (G-14) | **Bridge/Manual** | Free stock, POs |
| B5 | **Open purchase orders**: part, quantity, date placed | 5 sample shipments | `purchase_orders[]` | **Bridge/Manual** | Parts wait |
| B6 | **Shipment details**: carrier, tracking number, ETA, partial shipments | Sample (UPS, USPS, FedEx; two untracked) | `purchase_orders[].carrier/tracking/eta` | **Bridge/Manual** | Confirmed buildable, parts wait |
| B7 | Received shipments (to move into on-hand) | Manual "Received" button | `receive` | **Bridge** | Stock |
| B8 | **Supplier lead time** | 28 days, every part, any quantity (confirmed by you) | `supplier_lead_time_days` | Manual (confirm periodically) | Parts wait, order-by dates |
| B9 | **Unit prices** (hard-coded) | Placeholders: FC $55, ESC $75, 3115 motor $32, 2807 motor $24, VTX $40, camera $35, RX $25, GPS $18, Feather $30; the other 33 parts $4 | `bom.json` → `prices`, `consts.js` → `PRICES` | **Manual** (stays hard-coded) | PO cost, plan cost |
| B10 | Order multiple / pack size per part | Sample: 1, 10, 25 or 50 | `inventory.*.order_multiple` | Manual | PO quantities |
| B11 | **Make vs buy**: parts produced in-house (frames, plates, arms, guards, pads) | All treated as purchased with 28-day lead time | none (G-29) | **Bridge** (CAD / shop data) | Parts wait |
| B12 | For in-house parts: fabrication time per part, machine, raw material stock | Not modeled | none | **Bridge**: manufacturing analytics | Parts wait, line time |

### C. Product definition → what each drone needs

| # | Input | Jarvis today | Where it is set | Source | Feeds |
|---|---|---|---|---|---|
| C1 | **Confirmed BOM per drone** | From your lists, with 4 open assumptions: T100 GPS counted once; 3115 motor and Unify Pro32 shared; male JST read from "M - JAR SM 3 Pin M"; Marauder 7" has 2 × 2807 motors | `bom.json` → `drones`, `assumptions` | **Bridge** (CAD assemblies) or Manual | Everything |
| C2 | **Part ID mapping**: Jarvis `part_id` ↔ control room part key ↔ CAD part number | None | none (G-10) | **Bridge/Manual** | Everything |
| C3 | Product/model ID mapping (`UI_T100` ↔ control room product ↔ CAD assembly) | None | none (G-11) | **Bridge/Manual** | Orders, BOMs |
| C4 | Units of measure (pairs, sets, singles) | Counted as listed (e.g. "Gemfan 1050CL Pair", "7050 2L2R set") | none (G-12) | Manual | Stock counts |
| C5 | BOM versions / engineering changes | Not versioned | none | **Bridge** (CAD) | BOM accuracy |

### D. Demand → queue wait

| # | Input | Jarvis today (placeholder) | Where it is set | Source | Feeds |
|---|---|---|---|---|---|
| D1 | **Open customer orders**: model, quantity, date received | 3 hypothetical: 5 Marauder 10", 20 Marauder 7", 30 UI T100 | `orders[]` | **Bridge/Manual** | Queue, to-do, capacity |
| D2 | **Ship-by / needed-by date** per order | Sample dates | `orders[].needed_by` | **Bridge/Manual** | On-time status, to-do priority |
| D3 | Order priority rules (customer priority beyond earliest date) | Queue order (engine) / earliest ship-by (to-do) | none (G-15) | Manual | Queue order |
| D4 | Partial shipments allowed per customer | Offered as an option, not enforced | none | Manual | Quotes |
| D5 | Customer-supplied flag per order (links to B4) | Not modeled | none | **Bridge/Manual** | Parts need |

### E. Shipping → transit

| # | Input | Jarvis today | Where it is set | Source | Feeds |
|---|---|---|---|---|---|
| E1 | **Transit time to the customer** (per customer, region or carrier) | 3 days flat | `transit_days` | Manual | Delivery date |

### F. Policy settings (manual decisions)

| # | Input | Jarvis today | Where it is set |
|---|---|---|---|
| F1 | Reorder point (units of every drone that uses a part) | 75 | `reorder_point_units` |
| F2 | Reorder-up-to baseline | 100 | `baseline_units` |
| F3 | Capacity safety threshold (units free after open orders) | 50 | Inventory analysis setting |
| F4 | One shared line vs one line per model | Shared | `shared_line` |
| F5 | Quote range for the delivery curve | 10–500 units | engine/UI constant |
| F6 | Who approves purchase orders, and any budget limit | Not modeled (G-34) | none |
| F7 | **Monthly parts budget** (cash available for parts per calendar month) | None (optional what-if input) | Inventory analysis → segmented ordering |
| F8 | Default segmented-order policy: number of POs and days between them | 3 POs, 14 days apart (what-if default) | Inventory analysis → segmented ordering |
| F9 | **When a PO's cash leaves the business** (on order, on delivery, or on supplier terms such as net 30) | Assumed on the day the PO is placed | `segSim()` month grouping (G-44) |
| F10 | Whether suppliers accept split POs at the same price and order multiples | Assumed yes (prices hard-coded, multiples apply to every PO) | G-45 |

### Priority for trustworthy delivery estimates

1. **A1–A4, A13 (manufacturing analytics + live progress).** Without these, line time and the queue are guesses.
2. **B1, B2, B4, B5, B6 (stock, defects, customer-owned parts, POs, shipments).** Without these, parts wait and buildable counts are guesses.
3. **C1–C3 (confirmed BOMs and ID mapping).** Without these, nothing links between Jarvis, the control room repo and CAD.
4. **D1–D2, E1 (orders, ship-by dates, transit).**
5. A8–A12, B11–B12 (staffing, yield, downtime, in-house fabrication). These refine the estimates once 1–4 are in place.

Claude Code: copy this section into `docs/jarvis/INPUTS.md` in the control room repo during Phase 0, add a **"Found in control room repo"** column (path, table or service, or "not found"), and keep it updated as rows get bridged.

---

## 1. Setup

```bash
# In a working directory next to the control room repo:
git clone https://github.com/hectorgarcia2428/projectjarvisUI.git jarvis-src
cd control-room                     # your local checkout of the "control room" repo
git checkout -b feature/jarvis-integration
```

Confirm Jarvis runs before touching the control room repo:

```bash
cd ../jarvis-src/engine
python3 jarvis_inventory.py --state control_room_export.sample.json --now 2026-12-28T09:00 status
```

The output must match Section 6.1. If it doesn't, stop: the source checkout is not the reviewed version.

---

## 2. What Jarvis is (the known side)

### 2.1 File map

| Path | Role | Port to the control room repo? |
|---|---|---|
| `engine/jarvis_inventory.py` | **Authoritative logic**: allocation, buildable tiers, reorder, scheduling, quotes, export record, CLI | Yes, as the core module or service |
| `engine/bom.json` | Drones, BOMs, part names, **hard-coded price list**, supplier lead time (28 d), BOM assumptions | Yes (as seed data or config) |
| `engine/control_room_export.sample.json` | Sample record, format `jarvis-control-room/1` | Yes, as a test fixture |
| `engine/inventory.csv` | Sample stock counts (fallback input) | Test fixture only |
| `web/src/control_room.tmpl.html` | **Inventory analysis** page prototype: drone status overview with expandable gauge/slider/delivery curve, restock and segmented-ordering what-if, production queue, capacity vs open orders, purchase plan, shipments, export | Re-implement in the control room UI (or embed temporarily) |
| `web/src/todo.tmpl.html` | Production to-do prototype (day plan, checkboxes, overtime, threshold summary) | Re-implement in the control room UI |
| `web/src/workbench.tmpl.html` | Runs the engine in the browser via Pyodide, for experimentation | Optional; dev tool only |
| `web/src/consts.js` | Part names, BOMs, sample stock, `PRICES`, `LEAD_DAYS_DEFAULT` for the pages | Replace with API data |
| `web/src/index.html` | Tab shell for the three pages | Not needed if the control room repo has navigation |
| `build.py` | Builds `web/dist` from `web/src` + engine files | Not needed after porting |

> ⚠️ **Three implementations of the same logic exist in Jarvis**: Python (`jarvis_inventory.py`), Inventory analysis JS, and to-do JS. They were verified to agree for Inventory analysis, but the **to-do page uses a different production model** (G-20). The integration must collapse these into **one server-side implementation** that every screen calls.

### 2.2 Engine public surface (Python)

```python
load(bom_path, state_path, inv_csv, tz) -> Engine
Engine.run(orders=None, ...)             # allocation + schedule; returns pool / tracked / all / lots / res
Engine.buildable(pool, drone) -> (units, bottleneck_part)
Engine.confirm_info(R, drone) -> (units_confirmed_with_tracking, last_tracked_arrival)
Engine.reorder_alerts(pool) -> [ {part_id, covers_units, suggested_order_qty, order_cost, ...} ]
Engine.quote(drone, qty, due=None) -> {delivery, days_to_delivery, bound_by, short_parts, split_option, ...}
Engine.curve(drone) -> [ {qty, days} ]  # 10..500 step 10
Engine.snapshot() -> {drones, queue, reorder_alerts}
Engine.to_record() -> full jarvis-control-room/1 record
Engine.add_tracking(shipment_id, carrier, tracking, eta, qty=None)  # splits a PO
Engine.receive(shipment_id)
```

CLI: `status | queue | shipments | quote DRONE QTY [--due] | curve DRONE | ship ID | receive ID | add-order DRONE QTY | defect PART QTY | export`, all with `--state`, `--now`, `--tz`, `--json`.

### 2.3 Business rules (port exactly)

| # | Rule |
|---|---|
| R1 | **Free stock** = `on_hand − defective − held`. Queued orders take stock in queue order (first order first). |
| R2 | **Shared parts** are one pool per part; every drone using the part draws from it. |
| R3 | **Shipments:** a PO can be split into several shipments. Tracked (tracking number **and** ETA) → arrives on ETA. Untracked → `placed + supplier_lead_time_days` (estimate). |
| R4 | **Supplier lead time = 28 calendar days for every part, any quantity** (configurable single value). |
| R5 | **Prices are hard-coded** (`bom.json` → `prices`); never read from stock imports. |
| R6 | **Buildable tiers:** on shelf (free) · confirmed (free + tracked shipments; a unit counts only if **every** missing part is tracked) · including untracked POs. |
| R7 | **Reorder:** part position (free + all open shipments) below `reorder_point_units` (75) × (sum of that part's quantity across all drones that use it) → order up to `baseline_units` (100) × same, rounded up to `order_multiple`. |
| R8 | **Capacity threshold** (control room, default 50): units of each drone that should stay free after open orders; purchase plan = shortfall for open orders + top-up to threshold. |
| R9 | **Need-by / order-by:** need-by = when the line would start the order if parts were present; order-by = need-by − lead time; a part landing after need-by is a **gap** (line idle) and must be flagged. |
| R10 | **Line minutes** (control room/engine) = `qty × (build + flight_test) + ceil(qty/50) × pack`. |
| R11 | **Calendar:** work days Mon–Fri, `shift_start_hour` (8), `line_hours_per_day` (8); lead time and transit are calendar days. |
| R12 | **Scheduling:** one shared line by default (option: one line per drone). Orders run in queue order, but an order waiting on parts steps aside so the line never idles while other work is ready. |
| R13 | **Delivery** = ready to ship + `transit_days` (3). |
| R14 | **Quote** = new order placed now, behind the queue: queue wait → parts wait (open shipments earliest-first, then new purchase at lead time) → line → transit. If partly in stock, also offer a two-shipment split. |
| R15 | **To-do (current prototype):** build minutes per drone; flashing and flight testing per batch of 25; partial batches full time or pro-rated; per-day hour overrides; ticked work is logged and everything after it re-plans; priority = earliest ship-by. |
| R16 | **Drone status** (overview): **Shortage** if any open order for the drone needs parts that are not on any PO, or free buildable = 0; else **Buy soon** if any open order waits on an incoming PO, any BOM part is below the reorder point (R7), or free buildable < capacity threshold (R8); else **OK**. |
| R17 | **Segmented purchase what-if** (`segSim()`): for a new order of Q drones, units from free stock (n0) and from leftover open POs (nA − n0) come first; the remaining U drones are split into N near-equal segments. PO *i* is placed `now + i × spacing` and arrives `+ lead time` (R4). Parts per segment = cumulative need for the drones covered so far − parts already bought for this plan, rounded **up** to each part's order multiple. Build order on the line (after the line frees from the queue, R12): stock → open POs → segment 1…N, each starting at `max(previous finish, its parts arrival)`; pack once at the end; delivery = ready + transit (R13). Bulk = the same with N = 1. |
| R18 | **Segmented metrics:** total parts cost; spend in the next 30 days; highest single calendar month (cash grouped by PO date, see F9); cost-weighted average days parts wait before the line uses them; build pause = gaps between consecutive build runs; delay = segmented delivery − bulk delivery. |
| R19 | **Match line pace:** spacing = `ceil(((ceil(U/N) × (build + flight test minutes)) / (line hours × 60)) × 7/5)` calendar days (at least 1, N at least 2). **Fit to budget:** search N = 1…6 × spacing ∈ {7, 14, 21, 30, 35} days for plans whose highest month ≤ budget; pick the earliest delivery, then the fewest POs. |

### 2.4 Record format `jarvis-control-room/1`

```jsonc
{
  "format": "jarvis-control-room/1",
  "exported_at": "ISO-8601 UTC",
  "settings": { "baseline_units", "reorder_point_units", "transit_days", "line_hours_per_day",
                "shift_start_hour", "shared_line", "supplier_lead_time_days", "work_days" },
  "production_minutes": { "<DRONE>": { "build_per_unit", "flight_test_per_unit", "pack_per_50" } },
  "inventory": { "<PART_ID>": { "on_hand", "defective", "order_multiple", "lead_time_days*", "unit_cost*" } },
  "purchase_orders": [ { "id", "part_id", "qty", "placed", "carrier", "tracking", "eta",
                         "status", "expected_arrival", "arrival_basis" } ],
  "orders": [ { "id", "drone", "qty", "received", "needed_by" } ],
  "snapshot": { "as_of", "drones": {...}, "queue": [...], "reorder_alerts": [...] }
}
// * informational only: lead time and price always come from the price list / single lead-time setting
```

Keep this format as the control room repo's **import/export contract** during the transition, so data can move between Jarvis prototypes and the control room repo.

### 2.5 Drone and part identifiers in Jarvis

Drones: `MARAUDER_10`, `MARAUDER_7`, `UI_T100`, `UI_ESAD`. Parts: 42 IDs such as `FC_LUCID_H7`, `MOTOR_3115_900KV`, `T100_BATTERY_PAD` (full list in `engine/bom.json` → `parts`). **These IDs are Jarvis-internal** and must be mapped to the control room repo's and CAD's identifiers (G-10, G-11).

---

## 3. Gap register

Legend: **Blocking** = cannot finish the named phase without it. **Owner** = who must answer (H = human/business, C = Claude Code can discover from the control room repo). **Default** = what to use if the human says "proceed without it" (record it in `GAPS.md`).

### A. Unknowns about the `control room` repo (Claude Code discovers in Phase 0)

| ID | Gap | Why it matters | Owner | Blocking | Default |
|---|---|---|---|---|---|
| G-01 | The control room repo's languages, frameworks, versions (backend + frontend) | Decides whether the engine is imported as Python, wrapped as a service, or ported | C | Phase 2 | — |
| G-02 | How the control room UI is built and routed (SPA framework, server templates, desktop app?) | Decides how the three Jarvis screens become the control room repo components | C | Phase 5 | — |
| G-03 | Data storage: database engine, ORM, migrations tool | Jarvis currently stores state in JSON / browser storage | C | Phase 3 | — |
| G-04 | Existing domain models in the control room repo (parts, products, inventory, orders, work orders, suppliers, POs) | Avoid duplicate tables; map instead of create | C | Phase 3 | — |
| G-05 | Where and how CAD files live in the control room repo (format: STEP/SLDPRT/GLB…; viewer; part metadata) | Needed for BOM sourcing and 3D stock overlay | C + H | Phase 6 | Skip Phase 6 |
| G-06 | Authentication / roles in the control room repo | Who may place POs, edit BOMs, tick to-do tasks | C | Phase 4 | Reuse the control room repo auth; all actions require login |
| G-07 | API style (REST, GraphQL, RPC) and conventions | Endpoint design in Phase 4 | C | Phase 4 | REST, JSON |
| G-08 | Test framework, CI pipeline, lint/format rules, CLAUDE.md conventions | Golden tests must run in the control room repo's CI | C | Phase 2 | — |
| G-09 | Deployment and environments (where it runs, staging?) | Scheduling uses server time zone; Pyodide workbench needs CDN access | C + H | Phase 8 | — |

### B. Identity and data mapping (between Jarvis, the control room repo and CAD)

| ID | Gap | Why it matters | Owner | Blocking | Default |
|---|---|---|---|---|---|
| G-10 | **Part ID mapping**: Jarvis `part_id` ↔ the control room repo part key ↔ CAD part number | Nothing links without one shared key | H + C | Phase 3 | Create `jarvis_part_map` table; human fills it |
| G-11 | Drone/product ID mapping (`UI_T100` ↔ the control room repo product / CAD assembly) | Orders, BOMs and CAD views attach to products | H + C | Phase 3 | Same mapping table |
| G-12 | **Units of measure**: some parts are pairs/sets (`PROP_GEMFAN_1050CL_PAIR`, `PROP_HURRICANE_7050_3` 2L2R set, `PROP_1050_3_L/R`) | Counting pairs as singles over- or under-counts stock | H | Phase 3 | Count as listed in BOM; flag in UI |
| G-13 | **Stock statuses** the control room repo tracks (available, quarantine/defective, WIP, reserved, locations) | R1 needs on_hand, defective, held; WIP is not modeled in Jarvis | C + H | Phase 3 | Single location; WIP = 0 |
| G-14 | **Customer-supplied (consigned) inventory**: one customer supplies parts for their own drones | Must not count as company free stock or trigger company POs | H | Phase 3 | Add `owner` field to stock; exclude non-company stock from R1/R7 |
| G-15 | Order model in the control room repo: customer orders vs work orders; ship-by vs needed-by; partial shipments allowed? priority? | Queue and to-do depend on it | C + H | Phase 3 | One work order per customer order; priority = ship-by date |
| G-16 | **Work-order progress source**: built / flashed / tested counts per order | To-do currently uses manual checkboxes | C + H | Phase 5 | Keep checkboxes; store in DB |
| G-17 | PO and shipment data entry: who enters tracking numbers and ETAs, and where | R3, R6 depend on it | H | Phase 3 | Manual entry screen (port from control room) |

### C. Business data that is still placeholder

| ID | Gap | Current Jarvis value | Owner | Blocking | Default |
|---|---|---|---|---|---|
| G-20 | **One production model.** Control room/engine: build + flight test per unit + pack per 50. To-do: build per unit + flashing per batch of 25 + flight test per batch of 25. | Two conflicting models | H | Phase 2 | Adopt the to-do model (build/unit, flash/batch, test/batch) **plus** pack/50 in the engine; update R10 after approval |
| G-21 | Real production minutes per drone and per operation | M10 12, M7 10, T100 14, ESAD 6 min build (to-do); 10 + 4 min (engine); flash 15/25, test 60/25 | H | Phase 8 | Keep placeholders, label "sample" in UI |
| G-22 | **Real prices** | Placeholders in `bom.json` → `prices` | H | Phase 8 | Keep placeholders, label "sample" |
| G-23 | **Confirmed BOMs**, especially the 4 assumptions: T100 GPS counted once; 3115 motor shared; Unify Pro32 shared; male JST read from "M - JAR SM 3 Pin M"; Marauder 7" has 2 × 2807 motors | As listed in `bom.json` → `assumptions` | H (or CAD, G-05) | Phase 3 | Keep as is; show warning |
| G-24 | Real stock on hand, defective counts, order multiples | Sample values | H | Phase 8 | Sample fixture only in non-prod |
| G-25 | Thresholds: reorder point 75, baseline 100, capacity threshold 50 | Defaults | H | — | Keep defaults |
| G-26 | Shift hours, shift start, work days, **holidays** | 8 h from 8:00, Mon–Fri, no holidays | H | Phase 4 | Keep; add holiday table empty |
| G-27 | **Time zone of the shop** | Engine default `America/Chicago`; user's devices show `America/Monterrey` | H | Phase 4 | Store all times UTC; one configured shop time zone |
| G-28 | Transit time to customers (per customer/carrier?) | 3 days flat | H | — | Keep 3 days |
| G-29 | Make-vs-buy: parts produced in-house from CAD (frames, plates, arms, guards, pads) | Treated as purchased with 28-day lead time | H | Phase 6 | Keep purchased; add `make_or_buy` field defaulting to buy |

### D. Features Jarvis does not have yet (decide scope)

| ID | Gap | Owner | Default |
|---|---|---|---|
| G-30 | Shared, multi-user state (Jarvis pages store data per browser) | — | Solved by Phase 3 database |
| G-31 | Headcount, stations, parallel operations (build while another person flashes/tests) | H | Single resource (current behavior) |
| G-32 | Yield: build scrap rate, flight-test failure / rework rate | H | 100% yield |
| G-33 | Setup/changeover time, downtime, weather limits on flight testing | H | None |
| G-34 | PO approval workflow and budget limits (Jarvis "Place POs" only records POs locally) | H | Draft POs require one approver |
| G-35 | Alerts channel (threshold crossed, shipment overdue, order at risk) | H | In-app notifications only |
| G-36 | Carrier tracking integration (ETAs entered manually today) | H | Manual |
| G-37 | Audit log (who changed stock, BOM, settings) | C | Log every write with user + timestamp |
| G-38 | Quote-vs-actual history to calibrate estimates | C | Log every quote and every actual ship date |

### E. Governance and security

| ID | Gap | Owner | Default |
|---|---|---|---|
| G-40 | Secret management in the control room repo (if any integration needs keys) | C | Use the control room repo's mechanism; none needed today |
| G-41 | Policy for real data and CAD files in git | H | Never commit real data; fixtures only |
| G-42 | The public Jarvis artifact link holds sample data only; who owns retiring it after integration | H | Keep as demo, sample data only |
| G-43 | Code ownership/reviewers for the Jarvis module in the control room repo | H | Supervising engineer reviews every PR |
| G-44 | Payment timing for POs (on order, on receipt, net terms) — changes which month a segment's cash lands in (R18) | H | Cash on PO date |
| G-45 | Supplier rules for split orders: minimums per PO, shipping cost per PO, price changes for smaller lots | H | No extra cost per PO; same prices |
| G-46 | Placing future segments: who places segments 2…N on their dates, and whether they become scheduled/draft POs in the control room repo | H | Only segment 1 is placed; the rest are shown as a plan |

---

## 4. Target architecture (adapt to the control room repo's stack after Phase 0)

```
  CAD assemblies ──(BOM export / part numbers)──┐
                                                ▼
 Control room UI ─calls─▶  Jarvis API  ──▶  Jarvis engine (one implementation)  ──▶  Control room DB
 (control room,          /jarvis/*        allocation · schedule · quotes · plan       parts, bom_lines, stock,
  to-do, 3D view)                                                                      shipments, orders, progress,
                                                                                       settings, audit, quote_log
            ▲                                     │
            └──────── import/export: jarvis-control-room/1 JSON ────────────────────────┘
```

**Decision for the human (🛑 STOP after Phase 0):**

| Option | When to choose | Notes |
|---|---|---|
| **A. Import the Python engine as a module** | The control room backend is Python | Fastest; keep `jarvis_inventory.py` logic, replace `load()` with a DB adapter |
| **B. Run the engine as a small Python service** (FastAPI/Flask) | The control room backend is another language | The control room repo calls it over HTTP; one source of truth |
| **C. Port the engine to the control room repo's language** | Python can't be deployed | Highest effort; parity tests (Section 6) are mandatory |

In all options, the **front end must not re-implement the rules** (the root cause of three copies in Jarvis). Screens call the API.

### 4.1 Suggested data model (rename to the control room repo's conventions)

| Table | Columns (minimum) |
|---|---|
| `jarvis_part_map` | `jarvis_part_id`, `target_part_id`, `cad_part_number`, `uom`, `make_or_buy` |
| `parts` (or the control room repo's parts table) | id, name, `unit_price` (from hard-coded list, R5), `order_multiple` |
| `bom_lines` | product_id, part_id, qty_per_unit, bom_version |
| `stock` | part_id, on_hand, defective, owner (`company`/customer id), location |
| `po_shipments` | id, part_id, qty, placed_at, carrier, tracking, eta, received_at |
| `orders` | id, product_id, qty, received_at, needed_by, priority, customer_id |
| `work_progress` | order_id, op (`build`/`flash`/`test`/`pack`), qty, minutes, done_on, user_id |
| `production_times` | product_id, op, minutes, per (`unit`/`batch`), batch_size |
| `settings` | baseline_units, reorder_point_units, capacity_threshold, transit_days, line_hours_per_day, shift_start_hour, shared_line, supplier_lead_time_days, shop_time_zone |
| `day_overrides` | date, hours |
| `holidays` | date |
| `audit_log` | at, user_id, entity, entity_id, change_json |
| `quote_log` | at, product_id, qty, quoted_delivery, actual_delivery |

### 4.2 Suggested API (REST example)

| Method | Path | Engine call |
|---|---|---|
| GET | `/jarvis/status` | `snapshot()` + `reorder_alerts()` |
| GET | `/jarvis/queue` | `run()` |
| GET | `/jarvis/quote?product=&qty=&due=` | `quote()` |
| GET | `/jarvis/curve?product=` | `curve()` |
| GET | `/jarvis/capacity` | capacity rows + purchase plan (R8, R9) |
| GET | `/jarvis/drone-status` | status per drone (R16) |
| GET | `/jarvis/restock?product=&qty=` | parts to restock for that order size (needed, free, incoming, to buy, cost, reorder status) |
| GET | `/jarvis/segment-plan?product=&qty=&segments=&spacing=&budget=` | bulk vs segmented comparison (R17–R18) |
| GET | `/jarvis/segment-plan/pace` · `/fit-budget` | spacing / plan suggestions (R19) |
| POST | `/jarvis/segment-plan/place-first` | creates the first segment's draft PO (G-46) |
| GET | `/jarvis/todo?date=` | to-do planner (R15) |
| POST | `/jarvis/orders` · PATCH · DELETE | order edits |
| POST | `/jarvis/shipments/{id}/tracking` | `add_tracking()` |
| POST | `/jarvis/shipments/{id}/receive` | `receive()` |
| POST | `/jarvis/purchase-plan/draft` | creates draft POs (G-34) |
| POST | `/jarvis/progress` | logs to-do work (R15) |
| GET/POST | `/jarvis/export` · `/jarvis/import` | `jarvis-control-room/1` |

> The capacity/purchase-plan (R8–R9), drone status (R16), segmented-ordering what-if (R17–R19) and to-do planner (R15) logic currently exist **only in JavaScript**: `control_room.tmpl.html` → `renderCap()`, `droneStatus()`, `segSim()`, `restockRows()`, `lastIncoming()` and the pace/fit-budget handlers; `todo.tmpl.html` → `plan()`, `partsInfo()`. Phase 2 must port all of them into the engine first.

---

## 5. Phases

Each phase ends with a PR, a short summary in the PR description, and an update to `docs/jarvis/GAPS.md`.

### Phase 0: Discovery (read-only)
1. Read the control room repo's CLAUDE.md, README, folder structure, dependency manifests, DB schema/migrations, UI routing, CI config.
2. Search the control room repo for existing inventory, BOM, order, supplier, work-order and CAD code.
3. Fill `docs/jarvis/DISCOVERY.md` with answers to **G-01 … G-09** and any existing models relevant to **G-10 … G-17**.
3a. Copy Section 0.1 into `docs/jarvis/INPUTS.md` and fill the "Found in control room repo" column for every row, starting with the manufacturing analytics rows A1–A18.
4. Recommend architecture option A/B/C with reasons.

**Acceptance:** DISCOVERY.md and INPUTS.md committed on the branch; no code changes.
🛑 **STOP**: human chooses the architecture option and answers or defers each gap in sections B–E.

### Phase 1: Bring the code in
1. Copy `engine/` into the control room repo (e.g. `services/jarvis/` or `packages/jarvis/`; follow the control room repo layout). If history matters, use `git subtree add --prefix=<path> https://github.com/hectorgarcia2428/projectjarvisUI.git main --squash` (ask first).
2. Copy prototypes `web/src/*.tmpl.html` to `docs/jarvis/prototypes/` as **reference only** (not shipped).
3. Wire the module into the control room repo's packaging and CI without changing behavior.

**Acceptance:** CI green; `python -m <path>.jarvis_inventory ... status` reproduces Section 6.1.

### Phase 2: One engine, tested
1. Add **golden tests** (Section 6) in the control room repo's test framework.
2. Port **capacity + purchase plan** (R8–R9) from `renderCap()`, **drone status** (R16) from `droneStatus()`, the **segmented-ordering what-if** (R17–R19) from `segSim()`/`restockRows()`, and the **to-do planner** (R15) from `todo.tmpl.html` into the engine, with tests reproducing the prototype outputs (6.3, 6.4).
3. Resolve **G-20** (single production model) as approved; update rules table and tests in one PR.
4. Split the engine into: `domain` (pure rules, no I/O), `adapters` (JSON record, DB), `cli`.

**Acceptance:** all golden tests pass; no logic left that only exists in JS.

### Phase 3: Data layer
1. Implement the tables in 4.1 (or map to existing control room models from G-04) with migrations.
2. Implement the DB adapter that builds the engine inputs; keep the JSON adapter for import/export.
3. Implement `jarvis_part_map` (G-10, G-11), UoM (G-12), stock statuses and ownership (G-13, G-14).
4. Seed from `control_room_export.sample.json` in dev/test only.

**Acceptance:** importing the sample record into the DB and running `status` gives Section 6.1 output.
🛑 **STOP** if G-10 or G-14 is unanswered.

### Phase 4: API and permissions
1. Endpoints in 4.2 following G-07 conventions; auth/roles per G-06.
2. All times stored UTC; computed in the configured shop time zone (G-27); holidays and day overrides (G-26).
3. Audit log on every write (G-37); quote log on every quote (G-38).

**Acceptance:** API tests cover every endpoint; golden values reachable via API.

### Phase 5: UI in the control room repo
Re-create the screens with the control room repo's UI framework, using the prototypes as the visual and behavioral spec. Keep the page name **Inventory analysis** and its order: drone status overview first, then restock and segmented ordering, then the production queue.

| Prototype section | Control room component | Data |
|---|---|---|
| Drone status overview (one row per drone: status, reason, on shelf, quote for the chosen size) | `DroneStatusList` | `/drone-status`, `/quote` |
| Expanded drone: gauge, tiers, order-size slider, delivery breakdown, delivery curve | `DroneCapacityCard` (inside each row, collapsible) | `/status`, `/quote`, `/curve` |
| Restock and segmented ordering (drone tabs, inputs, bulk vs segmented cards, line schedules, segment table, spend by month, place segment 1) | `SegmentedOrderingPanel` | `/segment-plan*`, `/restock` |
| Parts to restock for the selected drone and order size | `RestockTable` | `/restock` |
| Production queue + new order | `ProductionQueue` | `/queue`, `/orders` |
| Inventory capacity vs open orders + purchase plan | `CapacityPanel` | `/capacity`, `/purchase-plan/draft` |
| Shipments (tracking, split, ETA edit, receive) | `ShipmentsPanel` | `/shipments/*` |
| Reorder alerts / parts ledger | `PartsLedger` | `/status` |
| Production to-do (days, checkboxes, overtime) | `TodoBoard` | `/todo`, `/progress`, `day_overrides` |
| Export / import | `JarvisDataTransfer` | `/export`, `/import` |

Interim option (ask first): embed `web/dist/*.html` in an iframe behind a feature flag while components are built. Those pages keep their own browser data, so never use them for real operations.

**Acceptance:** each component shows the same numbers as the API for the sample fixture.

### Phase 6: CAD link (needs G-05)
1. Read part numbers from CAD assembly metadata; fill `cad_part_number` in `jarvis_part_map`.
2. Generate BOMs from assemblies; diff against `bom_lines`; resolve G-23 assumptions from the CAD counts.
3. Mark make vs buy (G-29).
4. 3D overlay: export assemblies to glTF/GLB with node names = part numbers; color parts by status (red short/below threshold, amber waiting on untracked PO, green covered); click shows stock, held, shipments, lead time, coverage; highlight bottleneck and parts that a quote makes short.

**Acceptance:** for one drone, every BOM line maps to a CAD node (or is marked "not modeled"), and colors match `/status`.

### Phase 7: Workflow and alerts (G-34, G-35, G-36)
Draft-PO approval, alerts on threshold crossings / overdue shipments / at-risk orders, optional carrier tracking.

### Phase 8: Parallel run and go-live
1. Load real data (G-21, G-22, G-24) in production only.
2. Run alongside current process for 3–4 weeks; compare `quote_log` vs actual ship dates; tune production minutes.
3. Retire the prototype pages for real use; keep the public demo on sample data only (G-42).

---

## 6. Golden tests (must pass before and after every phase)

All with the fixture `engine/control_room_export.sample.json`, time zone `America/Chicago`, `--now 2026-12-28T09:00`.

### 6.1 `status`

| Drone | On shelf | Confirmed (tracked) | All in by | Incl. untracked POs |
|---|---|---|---|---|
| MARAUDER_10 | 55 | 55 | — | 73 |
| MARAUDER_7 | 38 | 38 | — | 38 |
| UI_T100 | 28 | 62 | Tue Dec 29 | 62 |
| UI_ESAD | 55 | 57 | Sat Jan 2 | 57 |

Reorder alerts: **8**, the first four in order: `M7_TOP_PLATE` (covers 38, order 70), `ESC_LUCID_4IN1_8S_60A` (47, 150), `ESAD_FEATHER_NRF52840` (57, 50), `ANT_24GHZ` (62, 50).

### 6.2 `queue`

| # | Drone | Qty | Line | Start | Ready to ship | Delivered |
|---|---|---|---|---|---|---|
| 1 | MARAUDER_10 | 5 | 1.5 h | Mon Dec 28 9:00 AM | Mon Dec 28 10:30 AM | Thu Dec 31 |
| 2 | MARAUDER_7 | 20 | 5.0 h | Mon Dec 28 10:30 AM | Mon Dec 28 3:30 PM | Thu Dec 31 |
| 3 | UI_T100 | 30 | 7.3 h | Mon Dec 28 3:30 PM | Tue Dec 29 2:50 PM | Fri Jan 1 |

### 6.3 `quote`

- `quote UI_T100 120` → delivery **Sun Jan 31** (35 days), **parts-bound**, line Mon Jan 25 9:00 AM → Thu Jan 28 2:00 PM (1,740 min), 28 of 120 in stock.
- `quote MARAUDER_7 20` → delivery **Sat Jan 2** (6 days), **queue-bound**.

### 6.4 Prototype-only logic (capture before porting)
Before porting R8–R9, R15 and R16–R19 (Phase 2), open the prototypes with the same fixture and pinned date (load the fixture with "Load pasted JSON" and pin the browser clock), record the capacity rows, purchase plan lines, drone statuses, the segmented comparison for **UI_T100 × 200** with 1 PO and with 4 POs 14 days apart, and the to-do day plan, and save them as JSON fixtures (`tests/fixtures/jarvis_capacity.json`, `jarvis_status.json`, `jarvis_segments.json`, `jarvis_todo.json`). The ported engine must reproduce them exactly, or the difference must be approved as part of G-20.

Generate machine-readable golden files with:
```bash
cd jarvis-src/engine
for c in status queue "quote UI_T100 120" "quote MARAUDER_7 20" "curve MARAUDER_10"; do
  python3 jarvis_inventory.py --state control_room_export.sample.json --now 2026-12-28T09:00 $c --json
done
```

---

## 7. Ready-to-paste prompts for Claude Code

**Phase 0**
> Read docs/jarvis/INTEGRATION_GUIDE.md (copied from projectjarvisUI). Do Phase 0 only: inspect this "control room" repository read-only and write docs/jarvis/DISCOVERY.md answering G-01 to G-09 and noting any existing models relevant to G-10 to G-17. Copy Section 0.1 into docs/jarvis/INPUTS.md and, for every row, record where the control room repo already holds that data (especially manufacturing analytics A1–A18) or "not found". Recommend architecture option A, B or C. Do not change code. Stop and summarize.

**Phase 1–2**
> Following docs/jarvis/INTEGRATION_GUIDE.md and the decisions in docs/jarvis/GAPS.md, do Phases 1 and 2 on branch feature/jarvis-integration. Add the golden tests from Section 6 first and make them pass. Port renderCap(), droneStatus(), segSim()/restockRows() and the to-do planner into the engine with fixtures. Do not change business rules R1–R19 except as approved for G-20. Open a PR.

**Phase 3–4**
> Do Phase 3 and 4 per the guide. Map to existing models where DISCOVERY.md found them. Stop if G-10 or G-14 is unanswered. Store times in UTC with the configured shop time zone. Every write goes to the audit log.

**Phase 5**
> Rebuild the Jarvis screens as components using this repo's UI framework, matching the prototypes in docs/jarvis/prototypes/ and the component table in Section 5. All numbers come from the Jarvis API; no business logic in the front end.

---

## 8. Snippet for the control room repo's CLAUDE.md

```markdown
## Jarvis module
- Business rules R1–R19 in docs/jarvis/INTEGRATION_GUIDE.md are fixed; changes need approval.
- One implementation of the rules lives in the Jarvis engine; UI calls the API only.
- Golden tests in tests/jarvis must pass; never update golden values without approval.
- Prices are hard-coded; supplier lead time is one setting (28 days default).
- Never commit real stock, prices, customer orders, tracking numbers or CAD files.
- Open gaps are tracked in docs/jarvis/GAPS.md; do not guess answers.
```

---

## 9. Human checklist (answers needed, in priority order)

Also fill or confirm every **Manual** row in Section 0.1.


1. Architecture option A / B / C (after Phase 0).
2. Part and product ID mapping owner and source (G-10, G-11).
3. How customer-supplied parts are recorded (G-14).
4. Single production model (G-20).
5. Shop time zone (G-27) and holidays (G-26).
6. Where work-order progress comes from (G-16).
7. CAD tool, file format, where part numbers live (G-05).
8. Real prices, production minutes and stock for go-live (G-21, G-22, G-24).
9. PO approval and alert channels (G-34, G-35); monthly parts budget, payment timing and split-order rules (F7, F9, G-44–G-46).
10. Policy on real data and CAD in git (G-41).
