# Jarvis — inventory, production and delivery planning

Jarvis plans inventory and production for Unmanned Industries' drones. It answers four questions:

1. **How many of each drone can we build right now**, given shared parts, defects and stock already held for open orders?
2. **When do we need to reorder**, and how much?
3. **When will an order be delivered**, given the production queue and how long missing parts take to arrive?
4. **What does the line work on today**, and how does tomorrow's plan change when today runs long or short?

Drones covered: Vandal Werx Marauder 10", Vandal Werx Marauder 7", UI T100 and UI ESAD.

> **All numbers in this repository are sample data**: stock counts, prices, production minutes, orders and tracking numbers are placeholders. Replace them before relying on any result. See [Configuration](#configuration).

---

## Architecture

```
                 ┌──────────────────────────────────────────────┐
                 │  engine/bom.json                             │
                 │  drones · BOMs · part names                  │
                 │  hard-coded price list · supplier lead time  │
                 └───────────────┬──────────────────────────────┘
                                 │
  stock counts, PO shipments,    ▼
  orders, production minutes  ┌──────────────────────────┐   status / queue / quote /
  (control_room_export.json)─▶│ engine/jarvis_inventory.py│─▶ curve / shipments (text or JSON)
                              │  allocation · scheduling │   + updated export record
                              └──────────────────────────┘
                                 ▲            │ same rules, same results
                                 │            ▼
        ┌────────────────────────┴────────────────────────────────────┐
        │ web/dist/  (static pages; one tabbed shell: index.html)      │
        │  • control_room.html  "Inventory analysis" tab: drone status  │
        │                       overview (expandable gauges, slider,   │
        │                       delivery curve), restock + segmented   │
        │                       ordering what-if, queue, capacity vs   │
        │                       open orders, purchase plan, shipments, │
        │                       "Export to Jarvis"                     │
        │  • todo.html          day-by-day production to-do list       │
        │  • workbench.html     runs the real engine in the browser    │
        │                       (Pyodide) to edit code/BOM/data live   │
        └─────────────────────────────────────────────────────────────┘
```

**One record format connects everything.** The Inventory analysis page's *Export to Jarvis* box produces a JSON record (`format: "jarvis-control-room/1"`) with stock, PO shipments, the production queue, production minutes, settings and a computed snapshot. The Python engine reads and writes the same record, and the to-do page and workbench load it. The engine and the control room were checked against each other: for the same moment in time they give identical buildable counts, queue dates and reorder alerts.

There is **no ERP integration** (Odoo is not used). Stock, orders and shipments are entered on the Inventory analysis page or exported from the in-house software in the record format above. **Prices are hard-coded**, and **every part has the same supplier lead time (28 days)** regardless of quantity.

### Core rules

| Concept | Rule |
|---|---|
| Free stock | `on_hand − defective − held for queued orders` (orders take stock first-in-first-out) |
| Shared parts | Each part is listed once; every drone that uses it draws from the same pool |
| Shipments | A PO can arrive as several shipments. Tracked shipment → arrives on its ETA. No tracking → PO date + lead time (estimate) |
| Buildable tiers | **On shelf** (free stock) · **Confirmed** (+ shipments that have tracking numbers; a unit counts only when *every* missing part is tracked) · **Including untracked POs** |
| Reorder | Part position (free + all open shipments) below the 75-unit level of every drone that uses it → order back up to 100, rounded to the part's order multiple |
| Capacity threshold | Units of each drone that should stay free after open orders (default 50); the purchase plan dates each part to land before the line needs it |
| Line time | `qty × (build + flight test) + ceil(qty / 50) × pack` minutes, Monday–Friday shifts; one shared line by default |
| Queue | An order waiting on parts steps aside so the line keeps working |
| Delivery quote | Queue wait → parts wait (open shipments first, then new purchases at lead time) → line time → transit |
| Drone status | Shortage (open orders need unordered parts, or nothing free) · Buy soon (orders wait on POs, parts below reorder point, or under the threshold) · OK |
| Segmented ordering what-if | Split the parts for a new order into 1–6 POs spaced N days apart (each still 28-day lead); compares customer delivery, spend in the next 30 days, highest month, idle parts and build pauses against one bulk PO; "Match line pace" and "Fit to budget" suggest a split |
| To-do page | Build minutes per drone; flashing and flight testing per batch of 25; per-day hours (overtime / short days); ticked tasks re-plan everything after them |

---

## Integrating into the `control room` repo

See [`docs/INTEGRATION_GUIDE.md`](docs/INTEGRATION_GUIDE.md): a phase-by-phase guide for Claude Code, the list of placeholder and bridged inputs (manufacturing analytics, stock, orders, prices), the gap register, business rules R1–R19 and golden tests.

## Repository layout

```
.
├── engine/
│   ├── jarvis_inventory.py              # planning engine + CLI (stdlib only)
│   ├── bom.json                         # drones, BOMs, price list, lead time
│   ├── control_room_export.sample.json  # sample record (orders, shipments, stock)
│   └── inventory.csv                    # sample stock counts (fallback input)
├── web/
│   ├── src/                             # page templates (edit these)
│   │   ├── index.html                   # tab shell: Inventory analysis · To-do · Workbench
│   │   ├── control_room.tmpl.html
│   │   ├── todo.tmpl.html
│   │   ├── workbench.tmpl.html
│   │   └── consts.js                    # part names, BOMs, sample stock, PRICES, lead time
│   └── dist/                            # built pages (host these)
├── docs/
│   └── INTEGRATION_GUIDE.md             # guide for integrating into the control room repo
├── build.py                             # web/src (+ engine files) → web/dist
├── requirements.txt
└── README.md
```

---

## Dependencies

| Part | Needs |
|---|---|
| Engine | Python **3.10+**, standard library only. On Windows also `tzdata` (in `requirements.txt`). |
| Web pages | Any modern browser. No build tools or npm. Fonts load from Google Fonts. |
| Workbench | Loads Pyodide 0.26.4 (Python in the browser) from `cdn.jsdelivr.net` on first use (~10 MB). Falls back to a fixed UTC offset if time-zone data is unavailable. |

---

## Installation

```bash
git clone <your-repo-url> jarvis
cd jarvis
python3 -m venv .venv && source .venv/bin/activate   # optional
pip install -r requirements.txt                       # only installs anything on Windows
```

## Using the engine (CLI)

```bash
cd engine
python jarvis_inventory.py --state control_room_export.sample.json status
python jarvis_inventory.py --state control_room_export.sample.json queue
python jarvis_inventory.py --state control_room_export.sample.json quote UI_T100 120 --due 2027-01-29
python jarvis_inventory.py --state control_room_export.sample.json curve MARAUDER_10
python jarvis_inventory.py --state control_room_export.sample.json shipments
```

Commands that change data save back to the `--state` file with a recomputed snapshot:

```bash
python jarvis_inventory.py --state my_export.json ship 2 --qty 60 --carrier DHL --tracking JD0146 --eta 2027-01-12
python jarvis_inventory.py --state my_export.json receive 2
python jarvis_inventory.py --state my_export.json add-order UI_T100 50 --due 2027-01-20
python jarvis_inventory.py --state my_export.json defect MOTOR_3115_900KV 6
```

Add `--json` to any read command for machine-readable output (for an agent or another service). `--now 2027-01-05T09:00` tests a different moment; `--tz` sets the time zone (default `America/Chicago`).

## Running the web pages

Serve `web/dist/` from any static web server (the tab shell loads the pages in iframes, which browsers restrict when opened directly from disk):

```bash
cd web/dist
python3 -m http.server 8000
# open http://localhost:8000/#inventory-analysis   (or #to-do, #workbench; old #control-room links still work)
```

Each browser keeps its own copy of page data (localStorage); pages do not share data automatically. To move data between them, use **Export to Jarvis** on the Inventory analysis page, and the **Load** boxes on the other pages.

After editing anything in `web/src/` or `engine/`, rebuild:

```bash
python build.py
```

---

## Configuration

| What | Where |
|---|---|
| **Prices** (hard-coded) | `engine/bom.json` → `prices` **and** `web/src/consts.js` → `PRICES`. Keep both in step, then `python build.py`. |
| **Supplier lead time** (all parts) | `engine/bom.json` → `supplier_lead_time_days` and `consts.js` → `LEAD_DAYS_DEFAULT` (default 28); also adjustable in each page's settings |
| BOMs and parts | `engine/bom.json` → `parts`, `drones` and `consts.js` → `PARTS`, `DRONES` |
| Reorder level / baseline, capacity threshold, line hours, shift start, transit days, shared vs per-drone line | Settings on the Inventory analysis page (exported in the record) |
| Production minutes | Inventory analysis settings (build, flight test per unit, pack per 50); to-do page (build per drone, flashing and flight testing per batch of 25) |

### BOM assumptions to confirm
Listed in `engine/bom.json` → `assumptions`:
- UI T100 lists "Beitian BE-252I" and "Beltian BE-2521": counted as **one** GPS.
- The 3115-900KV motor (Marauder 10" and T100) and the Unify Pro32 DP (Triumph/TBS) are each treated as one shared part.
- "M - JAR SM 3 Pin M" read as the male JST SM 3-pin connector; ESAD's female connector is a separate part.
- Marauder 7" keeps **2** Brother Hobby 2807 motors as listed (a quad usually needs 4).

---

## Data and security

- **Never commit real exports.** `control_room_export.json`, `*.export.json`, `*.real.csv/json` and `data/private/` are git-ignored. Only `*.sample.*` files belong in the repository.
- There are no API keys, passwords or credentials in this project. If a future integration needs one, put it in a `.env` file (ignored) and commit a `.env.example` with placeholder values.
- A hosted copy of the pages that is shared publicly should only ever contain sample data.

## Known limitations

- Sample data throughout; BOM assumptions above are unconfirmed.
- Page data lives in each browser; there is no shared database or multi-user state.
- The planning logic exists in three places (Python engine, Inventory analysis JS, to-do JS); drone status, segmented ordering, capacity/purchase plan and the to-do planner exist only in JS so far and must be kept in step.
- Parts supplied by a customer for their own drones are not yet modeled separately from company stock.
- No headcount, parallel stations, holidays, setup times or yield/failure rates in the schedule.
- Tracking numbers and ETAs are entered by hand (no carrier integration).
- Parts made in-house (e.g. from CAD files) are treated like purchased parts with the same lead time.

## Next steps

1. Replace sample stock, prices and production minutes with real values; confirm the BOM assumptions.
2. Move page state to a shared database behind a small API around `jarvis_inventory.py`.
3. Feed stock status, work-order progress and measured production times from the in-house software.
4. Link CAD part numbers to `part_id` so BOMs come from the assemblies and stock status can be shown on the 3D models.
