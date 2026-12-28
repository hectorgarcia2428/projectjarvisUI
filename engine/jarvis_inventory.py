#!/usr/bin/env python3
"""
Jarvis Inventory & Order-Flow Engine (v2)  --  Unmanned Industries
=================================================================
Same logic as the Jarvis control room page, so the two always agree.

Data
----
bom.json                     drones, BOMs, part names (shared parts listed once), the
                             HARD-CODED PRICE LIST for new inventory, and the supplier lead time.
control_room_export.json     the record from the control room's "Export to Jarvis" box:
                             stock counts, PO shipments (carrier / tracking / ETA), production
                             queue, production minutes and settings. No ERP: stock and orders
                             are entered in the control room (or the in-house software) and
                             exported here.
inventory.csv  (fallback)    if no state file is given: stock only, no POs or queue.

Rules
-----
* Free stock      = on_hand - defective - stock held for queued orders (first order first).
* Prices          = hard-coded in bom.json "prices" (never read from stock files).
* Lead time       = one supplier lead time for every part and any quantity: 4 weeks (28 days)
                    by default, bom.json "supplier_lead_time_days" or the control room setting.
* Shipments       = parts arrive per shipment, not per PO. A PO can be split into several
                    shipments, each with its own carrier, tracking number and ETA.
                    Tracked shipment -> arrival = its ETA.
                    No tracking yet  -> arrival = PO date + 28-day lead time (estimate).
* Buildable tiers per drone:
      on_shelf                  free stock only
      confirmed_with_tracking   free stock + shipments that HAVE a tracking number
                                (a unit counts only once every missing part is tracked)
      including_untracked_pos   + POs with no tracking yet
* Reorder         = a part's position (free + all open shipments) below the 75-unit level
                    of every drone that uses it -> order back up to 100, in order multiples.
* Schedule        = line minutes per order = qty*(build+flight test) + ceil(qty/50)*pack.
                    Work days Mon-Fri, shift start + line hours per day. One shared line by
                    default; an order waiting on parts steps aside so the line keeps working.
                    Delivery = ready to ship + transit days.
* Quotes          = a new order placed now, behind the queue: waits for the queue, then for
                    short parts (open shipments first, earliest arrival first, then new
                    purchases at lead time), then the line, then transit.

CLI
---
  python jarvis_inventory.py --state control_room_export.json status
  python jarvis_inventory.py --state control_room_export.json queue
  python jarvis_inventory.py --state control_room_export.json quote UI_T100 120 --due 2026-12-24
  python jarvis_inventory.py --state control_room_export.json curve MARAUDER_10
  python jarvis_inventory.py --state control_room_export.json shipments
  python jarvis_inventory.py --state ... ship 2 --qty 60 --carrier DHL --tracking JD0146 --eta 2026-12-12
  python jarvis_inventory.py --state ... receive 2
  python jarvis_inventory.py --state ... add-order UI_T100 50 --due 2026-12-20
  python jarvis_inventory.py --state ... defect MOTOR_3115_900KV 6
  python jarvis_inventory.py --state ... export            # print refreshed record (with snapshot)
Add --json to any read command for machine-readable output (for the Jarvis agent).
Commands that change data (ship, receive, add-order, defect) save back to the --state file
with a recomputed snapshot, ready to load into the control room ("Load pasted JSON").
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
DAY = timedelta(days=1)
FORMAT = "jarvis-control-room/1"


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #
@dataclass
class Part:
    part_id: str
    name: str
    on_hand: int = 0
    defective: int = 0
    lead_time_days: int = 14
    unit_cost: float = 0.0
    order_multiple: int = 1


@dataclass
class Shipment:
    """One shipment of a PO. Splitting a PO creates more of these."""
    id: int
    part_id: str
    qty: int
    placed: datetime
    carrier: str = ""
    tracking: str = ""
    eta: str = ""                       # YYYY-MM-DD

    @property
    def tracked(self) -> bool:
        return bool(self.tracking and self.eta)


@dataclass
class Order:
    id: int
    drone: str
    qty: int
    received: datetime
    needed_by: str | None = None        # YYYY-MM-DD


@dataclass
class Drone:
    drone_id: str
    name: str
    bom: dict[str, int]
    build_min: float = 10
    test_min: float = 4
    pack_min_per_50: float = 20


@dataclass
class Settings:
    baseline_units: int = 100
    reorder_point_units: int = 75
    transit_days: int = 3
    line_hours_per_day: float = 8
    shift_start_hour: int = 8
    shared_line: bool = True
    supplier_lead_time_days: int = 28
    work_days: list[int] = field(default_factory=lambda: [0, 1, 2, 3, 4])


class Engine:
    def __init__(self, parts, drones, shipments, orders, settings, tz, now=None):
        self.parts: dict[str, Part] = parts
        self.drones: dict[str, Drone] = drones
        self.shipments: list[Shipment] = shipments
        self.orders: list[Order] = orders
        self.s: Settings = settings
        self.tz = tz
        self.now = now or datetime.now(tz)
        self.use: dict[str, dict[str, int]] = {}
        for d in drones.values():
            for p, q in d.bom.items():
                self.use.setdefault(p, {})[d.drone_id] = q

    # ---------------- calendar ----------------
    def _day_window(self, d: date):
        start = datetime.combine(d, time(hour=int(self.s.shift_start_hour)), self.tz)
        return start, start + timedelta(hours=self.s.line_hours_per_day)

    def align(self, t: datetime) -> datetime:
        """Next moment the line is working (t itself if it already is)."""
        for _ in range(60):
            d = t.date()
            if d.weekday() in self.s.work_days:
                s, e = self._day_window(d)
                if t < s:
                    return s
                if t < e:
                    return t
            t = datetime.combine(d + DAY, time(0), self.tz)
        return t

    def add_work_minutes(self, t: datetime, minutes: float) -> datetime:
        t = self.align(t)
        for _ in range(10000):
            _, e = self._day_window(t.date())
            avail = (e - t).total_seconds() / 60
            if minutes <= avail:
                return t + timedelta(minutes=minutes)
            minutes -= avail
            t = self.align(e + timedelta(seconds=1))
        return t

    # ---------------- helpers ----------------
    def eta_dt(self, s: str) -> datetime:
        return datetime.combine(date.fromisoformat(s), time(12), self.tz)

    def est_arrival(self, sh: Shipment) -> datetime:
        return sh.placed + timedelta(days=self.parts[sh.part_id].lead_time_days)

    def arrival(self, sh: Shipment) -> datetime:
        return self.eta_dt(sh.eta) if sh.tracked else self.est_arrival(sh)

    def shipment_status(self, sh: Shipment) -> str:
        if not sh.tracked:
            return "Ordered, no tracking"
        a = self.arrival(sh)
        late = round((a - self.est_arrival(sh)) / DAY)
        if a < self.now - timedelta(hours=12):
            return "Overdue"
        return f"In transit, delayed {late}d" if late > 0 else "In transit"

    def line_minutes(self, drone: str, qty: int) -> float:
        d = self.drones[drone]
        return qty * (d.build_min + d.test_min) + math.ceil(qty / 50) * d.pack_min_per_50

    def per_set(self, p: str) -> int:
        return sum(self.use[p].values())

    def buildable(self, pool: dict[str, int], drone: str) -> tuple[int, str]:
        best, bn = math.inf, ""
        for p, q in self.drones[drone].bom.items():
            n = pool[p] // q
            if n < best:
                best, bn = n, p
        return int(best), bn

    # ---------------- core: allocate + schedule ----------------
    def run(self, orders: list[Order] | None = None) -> dict:
        orders = self.orders if orders is None else orders
        pool = {p: max(0, x.on_hand - x.defective) for p, x in self.parts.items()}
        lots: dict[str, list[dict]] = {}
        for sh in self.shipments:
            lots.setdefault(sh.part_id, []).append(
                {"id": sh.id, "a": self.arrival(sh), "q": sh.qty, "trk": sh.tracked})
        for L in lots.values():
            L.sort(key=lambda x: x["a"])

        res = []
        for o in orders:
            alloc, short, ready = {}, [], o.received
            for p, per in self.drones[o.drone].bom.items():
                need = per * o.qty
                take = min(need, pool[p])
                pool[p] -= take
                alloc[p] = take
                if need > take:
                    rem, arr, po, est = need - take, o.received, 0, False
                    for l in lots.get(p, []):
                        if not rem:
                            break
                        u = min(rem, l["q"])
                        if u > 0:
                            l["q"] -= u; rem -= u; po += u
                            arr = max(arr, l["a"])
                            est |= not l["trk"]
                    if rem > 0:
                        arr = max(arr, o.received + timedelta(days=self.parts[p].lead_time_days))
                        est = True
                    short.append({"part_id": p, "short": need - take, "from_open_shipments": po,
                                  "buy_now": rem, "arrives": arr, "estimate": est})
                    ready = max(ready, arr)
            due = datetime.combine(date.fromisoformat(o.needed_by), time(23, 59), self.tz) if o.needed_by else None
            res.append({"order": o, "alloc": alloc, "short": short, "ready": ready,
                        "mins": self.line_minutes(o.drone, o.qty), "due": due})

        # schedule each line: highest-priority order whose parts are ready; never idle behind a parts wait
        lines: dict[str, list[dict]] = {}
        for r in res:
            lines.setdefault("all" if self.s.shared_line else r["order"].drone, []).append(r)
        for L in lines.values():
            cur, left = self.align(self.now), list(L)
            while left:
                idx = next((i for i, r in enumerate(left)
                            if self.align(max(r["ready"], self.now)) <= cur), None)
                if idx is None:
                    cur = self.align(min(max(r["ready"], self.now) for r in left))
                    continue
                r = left.pop(idx)
                r["start"] = cur
                r["fin"] = self.add_work_minutes(cur, r["mins"])
                cur = r["fin"]
        for r in res:
            r["delivery"] = r["fin"] + timedelta(days=self.s.transit_days)
            r["late"] = r["due"] is not None and r["delivery"] > r["due"]
            r["slack_days"] = math.floor((r["due"] - r["delivery"]) / DAY) if r["due"] else None

        tracked = {p: pool[p] + sum(l["q"] for l in lots.get(p, []) if l["trk"]) for p in pool}
        everything = {p: tracked[p] + sum(l["q"] for l in lots.get(p, []) if not l["trk"]) for p in pool}
        return {"pool": pool, "tracked": tracked, "all": everything, "lots": lots, "res": res}

    def confirm_info(self, R: dict, drone: str) -> tuple[int, datetime | None]:
        """Units buildable once tracked shipments land, and when the last needed one lands."""
        n, _ = self.buildable(R["tracked"], drone)
        last = None
        for p, per in self.drones[drone].bom.items():
            need = n * per - R["pool"][p]
            if need <= 0:
                continue
            for l in (x for x in R["lots"].get(p, []) if x["trk"] and x["q"] > 0):
                if need <= 0:
                    break
                need -= l["q"]
                last = max(last, l["a"]) if last else l["a"]
        return n, last

    def reorder_alerts(self, pool: dict[str, int]) -> list[dict]:
        on_order = {p: 0 for p in self.parts}
        for sh in self.shipments:
            on_order[sh.part_id] += sh.qty
        out = []
        for p in self.use:
            x, ps = self.parts[p], self.per_set(p)
            pos = pool[p] + on_order[p]
            cov = pos // ps
            if cov < self.s.reorder_point_units:
                qty = math.ceil((self.s.baseline_units * ps - pos) / x.order_multiple) * x.order_multiple
                out.append({"part_id": p, "name": x.name, "covers_units": cov, "position": pos,
                            "suggested_order_qty": qty, "order_cost": round(qty * x.unit_cost, 2),
                            "lead_time_days": x.lead_time_days, "used_by": list(self.use[p])})
        return sorted(out, key=lambda r: r["covers_units"])

    # ---------------- quotes ----------------
    def line_free(self, R: dict, drone: str) -> datetime:
        fins = [r["fin"] for r in R["res"] if self.s.shared_line or r["order"].drone == drone]
        return self.align(max(fins) if fins else self.now)

    def quote(self, drone: str, qty: int, due: str | None = None, split: bool = True) -> dict:
        R0 = self.run()
        R = self.run(self.orders + [Order(0, drone, qty, self.now, due)])
        r = R["res"][-1]
        free = self.line_free(R0, drone)
        queue_wait = max(timedelta(0), min(r["start"], free) - self.now)
        parts_wait = max(timedelta(0), r["start"] - max(free, self.now))
        in_stock, _ = self.buildable(R0["pool"], drone)
        d = self.drones[drone]
        out = {
            "drone": drone, "qty": qty, "as_of": self.now.isoformat(),
            "delivery": r["delivery"].isoformat(), "days_to_delivery": max(0, math.ceil((r["delivery"] - self.now) / DAY)),
            "ready_to_ship": r["fin"].isoformat(), "line_start": r["start"].isoformat(), "line_frees_up": free.isoformat(),
            "bound_by": "parts" if r["short"] and r["ready"] > free else "queue",
            "wait_queue_hours": round(queue_wait.total_seconds() / 3600, 1),
            "wait_parts_hours": round(parts_wait.total_seconds() / 3600, 1),
            "line_minutes": {"build": qty * d.build_min, "flight_test": qty * d.test_min,
                             "pack": math.ceil(qty / 50) * d.pack_min_per_50, "total": r["mins"]},
            "transit_days": self.s.transit_days,
            "units_in_stock": min(in_stock, qty),
            "short_parts": [{**s, "arrives": s["arrives"].isoformat(),
                             "buy_cost": round(s["buy_now"] * self.parts[s["part_id"]].unit_cost, 2)}
                            for s in sorted(r["short"], key=lambda s: s["arrives"], reverse=True)],
            "buy_now_cost": round(sum(s["buy_now"] * self.parts[s["part_id"]].unit_cost for s in r["short"]), 2),
        }
        if due:
            out.update({"needed_by": due, "on_time": not r["late"], "slack_days": r["slack_days"]})
        if split and 0 < in_stock < qty:
            Rs = self.run(self.orders + [Order(0, drone, in_stock, self.now), Order(0, drone, qty - in_stock, self.now)])
            out["split_option"] = {"first_qty": in_stock, "first_delivery": Rs["res"][-2]["delivery"].isoformat(),
                                   "rest_qty": qty - in_stock, "rest_delivery": Rs["res"][-1]["delivery"].isoformat()}
        return out

    def curve(self, drone: str, sizes=range(10, 501, 10)) -> list[dict]:
        return [{"qty": q, "days": self.quote(drone, q, split=False)["days_to_delivery"]} for q in sizes]

    # ---------------- snapshot / export ----------------
    def snapshot(self) -> dict:
        R = self.run()
        drones = {}
        for k in self.drones:
            n, last = self.confirm_info(R, k)
            drones[k] = {"on_shelf": self.buildable(R["pool"], k)[0], "confirmed_with_tracking": n,
                         "confirmed_all_in_by": iso_utc(last) if last else None,
                         "including_untracked_pos": self.buildable(R["all"], k)[0]}
        return {
            "as_of": iso_utc(self.now),
            "drones": drones,
            "queue": [{"id": r["order"].id, "drone": r["order"].drone, "qty": r["order"].qty,
                       "line_minutes": r["mins"], "start": iso_utc(r["start"]),
                       "ready_to_ship": iso_utc(r["fin"]),
                       "delivery": iso_utc(r["delivery"]), "late": r["late"],
                       "parts_basis": "estimate" if any(s["estimate"] for s in r["short"]) else "tracked_or_in_stock"}
                      for r in R["res"]],
            "reorder_alerts": [{"part_id": a["part_id"], "covers_units": a["covers_units"],
                                "suggested_order_qty": a["suggested_order_qty"]} for a in self.reorder_alerts(R["pool"])],
        }

    def to_record(self) -> dict:
        u = lambda t: iso_utc(t)
        s = self.s
        return {
            "format": FORMAT, "exported_at": u(datetime.now(self.tz)),
            "settings": {"baseline_units": s.baseline_units, "reorder_point_units": s.reorder_point_units,
                         "transit_days": s.transit_days, "line_hours_per_day": s.line_hours_per_day,
                         "shift_start_hour": s.shift_start_hour, "shared_line": s.shared_line,
                         "supplier_lead_time_days": s.supplier_lead_time_days, "work_days": s.work_days},
            "production_minutes": {k: {"build_per_unit": d.build_min, "flight_test_per_unit": d.test_min,
                                       "pack_per_50": d.pack_min_per_50} for k, d in self.drones.items()},
            "inventory": {p: {"on_hand": x.on_hand, "defective": x.defective, "lead_time_days": x.lead_time_days,
                              "unit_cost": x.unit_cost, "order_multiple": x.order_multiple} for p, x in self.parts.items()},
            "purchase_orders": [{"id": sh.id, "part_id": sh.part_id, "qty": sh.qty, "placed": u(sh.placed),
                                 "carrier": sh.carrier, "tracking": sh.tracking, "eta": sh.eta,
                                 "status": self.shipment_status(sh), "expected_arrival": u(self.arrival(sh)),
                                 "arrival_basis": "tracked" if sh.tracked else "lead_time_estimate"} for sh in self.shipments],
            "orders": [{"id": o.id, "drone": o.drone, "qty": o.qty, "received": u(o.received),
                        "needed_by": o.needed_by} for o in self.orders],
            "snapshot": self.snapshot(),
        }

    # ---------------- changes ----------------
    def add_tracking(self, shipment_id: int, carrier: str, tracking: str, eta: str, qty: int | None = None) -> Shipment:
        sh = next((x for x in self.shipments if x.id == shipment_id), None)
        if not sh:
            raise KeyError(f"No open shipment with id {shipment_id}")
        date.fromisoformat(eta)
        qty = sh.qty if qty is None else max(1, min(sh.qty, qty))
        if qty < sh.qty:                                   # split the PO into its own shipment
            sh.qty -= qty
            new = Shipment(max(x.id for x in self.shipments) + 1, sh.part_id, qty, sh.placed, carrier, tracking, eta)
            self.shipments.append(new)
            return new
        sh.carrier, sh.tracking, sh.eta = carrier, tracking, eta
        return sh

    def receive(self, shipment_id: int) -> Shipment:
        sh = next(x for x in self.shipments if x.id == shipment_id)
        self.parts[sh.part_id].on_hand += sh.qty
        self.shipments.remove(sh)
        return sh


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #
def iso_utc(t: datetime) -> str:
    """Same timestamp format the control room writes (UTC, milliseconds, Z)."""
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def parse_dt(s: str, tz) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(tz)


def load(bom_path: Path, state_path: Path | None, inv_csv: Path, tz) -> Engine:
    cfg = json.loads(Path(bom_path).read_text())
    names = cfg["parts"]
    drones = {k: Drone(k, d["name"], {p: int(q) for p, q in d["bom"].items()}) for k, d in cfg["drones"].items()}
    prices = {p: float(v) for p, v in cfg.get("prices", {}).items()}
    lead = int(cfg.get("supplier_lead_time_days", 28))
    parts = {p: Part(p, n) for p, n in names.items()}
    settings, shipments, orders = Settings(supplier_lead_time_days=lead), [], []

    if state_path:
        j = json.loads(Path(state_path).read_text())
        if j.get("format") != FORMAT:
            print(f"warning: state format {j.get('format')!r}, expected {FORMAT!r}", file=sys.stderr)
        st = j.get("settings", {})
        settings = Settings(**{"supplier_lead_time_days": lead, **{k: st[k] for k in Settings.__dataclass_fields__ if k in st}})
        for k, m in j.get("production_minutes", {}).items():
            if k in drones:
                drones[k].build_min = float(m.get("build_per_unit", 10))
                drones[k].test_min = float(m.get("flight_test_per_unit", 4))
                drones[k].pack_min_per_50 = float(m.get("pack_per_50", 20))
        for p, x in j.get("inventory", {}).items():
            if p in parts:
                parts[p] = Part(p, names[p], int(x.get("on_hand", 0)), int(x.get("defective", 0)),
                                order_multiple=max(1, int(x.get("order_multiple", 1))))
        shipments = [Shipment(int(l["id"]), l["part_id"], int(l["qty"]), parse_dt(l["placed"], tz),
                              l.get("carrier") or "", l.get("tracking") or "", l.get("eta") or "")
                     for l in j.get("purchase_orders", []) if l.get("part_id") in parts]
        orders = [Order(int(o["id"]), o["drone"], int(o["qty"]), parse_dt(o["received"], tz), o.get("needed_by"))
                  for o in j.get("orders", []) if o.get("drone") in drones]
    elif Path(inv_csv).exists():
        with open(inv_csv, newline="") as f:
            for row in csv.DictReader(f):
                p = row["part_id"].strip()
                if p in parts:
                    parts[p] = Part(p, names[p], int(float(row.get("on_hand") or 0)), int(float(row.get("defective") or 0)),
                                    order_multiple=max(1, int(float(row.get("order_multiple") or 1))))
    # one lead time for every part; prices only from the hard-coded list
    for p, x in parts.items():
        x.lead_time_days = settings.supplier_lead_time_days
        x.unit_cost = prices.get(p, 0.0)
    return Engine(parts, drones, shipments, orders, settings, tz)


def save(engine: Engine, path: Path) -> None:
    Path(path).write_text(json.dumps(engine.to_record(), indent=1))


# --------------------------------------------------------------------------- #
# Printing
# --------------------------------------------------------------------------- #
def fdt(t) -> str:
    t = datetime.fromisoformat(t) if isinstance(t, str) else t
    return t.strftime("%a %b %d %I:%M %p").replace(" 0", " ")


def fd(t) -> str:
    t = datetime.fromisoformat(t) if isinstance(t, str) else t
    return t.strftime("%a %b %d").replace(" 0", " ")


def table(rows, cols, heads):
    data = [[str(r.get(c, "")) for c in cols] for r in rows]
    w = [max([len(h)] + [len(x[i]) for x in data]) for i, h in enumerate(heads)]
    print("  ".join(h.ljust(w[i]) for i, h in enumerate(heads)))
    print("  ".join("-" * x for x in w))
    for x in data:
        print("  ".join(v.ljust(w[i]) for i, v in enumerate(x)))


def cmd_status(e: Engine, as_json: bool):
    snap = e.snapshot()
    R = e.run()
    alerts = e.reorder_alerts(R["pool"])
    if as_json:
        print(json.dumps({**snap, "reorder_alerts": alerts}, indent=2)); return
    print(f"\nJARVIS STATUS  as of {fdt(e.now)}")
    rows = [{"d": e.drones[k].name, **v, "by": fd(datetime.fromisoformat(v["confirmed_all_in_by"]).astimezone(e.tz)) if v["confirmed_all_in_by"] else ""}
            for k, v in snap["drones"].items()]
    table(rows, ["d", "on_shelf", "confirmed_with_tracking", "by", "including_untracked_pos"],
          ["Drone", "On shelf", "Confirmed (tracked)", "All in by", "Incl. untracked POs"])
    print(f"\nREORDER ALERTS ({len(alerts)})")
    if alerts:
        table(alerts, ["part_id", "covers_units", "suggested_order_qty", "order_cost", "lead_time_days"],
              ["Part", "Covers", "Order qty", "Cost $", "Lead d"])
        print(f"Total: ${sum(a['order_cost'] for a in alerts):,.2f}")


def cmd_queue(e: Engine, as_json: bool):
    R = e.run()
    rows = [{"#": i + 1, "id": r["order"].id, "drone": r["order"].drone, "qty": r["order"].qty,
             "line": f"{r['mins'] / 60:.1f} h",
             "parts": ("waits " + fd(r["ready"]) + (" (est.)" if any(s["estimate"] for s in r["short"]) else " (tracked)")) if r["short"] else "in stock",
             "start": fdt(r["start"]), "ready": fdt(r["fin"]), "delivery": fd(r["delivery"]),
             "due": (("LATE " if r["late"] else "ok ") + f"{r['slack_days']:+d}d") if r["due"] else ""} for i, r in enumerate(R["res"])]
    if as_json:
        print(json.dumps(e.snapshot()["queue"], indent=2)); return
    print(f"\nPRODUCTION QUEUE  as of {fdt(e.now)}  ({'shared line' if e.s.shared_line else 'line per drone'})")
    table(rows, ["#", "id", "drone", "qty", "line", "parts", "start", "ready", "delivery", "due"],
          ["#", "ID", "Drone", "Qty", "Line", "Parts", "Start", "Ready to ship", "Delivered", "Needed by"])


def cmd_quote(e: Engine, drone, qty, due, as_json):
    q = e.quote(drone, qty, due)
    if as_json:
        print(json.dumps(q, indent=2)); return
    print(f"\nQUOTE: {qty} x {e.drones[drone].name}  (placed {fdt(e.now)})")
    print(f"Delivery ............. {fd(q['delivery'])}  ({q['days_to_delivery']} days)")
    if due:
        print(f"Needed by ............ {due}  ->  {'ON TIME' if q['on_time'] else 'LATE'} ({q['slack_days']:+d} days)")
    print(f"Bound by ............. {q['bound_by'].upper()}  (queue wait {q['wait_queue_hours']} h, parts wait {q['wait_parts_hours']} h)")
    print(f"Line frees up ........ {fdt(q['line_frees_up'])}")
    lm = q["line_minutes"]
    print(f"Line ................. {fdt(q['line_start'])} -> {fdt(q['ready_to_ship'])}  "
          f"(build {lm['build']:.0f} + test {lm['flight_test']:.0f} + pack {lm['pack']:.0f} = {lm['total']:.0f} min)")
    print(f"Transit .............. {q['transit_days']} days")
    print(f"In stock ............. {q['units_in_stock']} of {qty} units")
    if q["short_parts"]:
        print(f"\nShort parts (buy now: ${q['buy_now_cost']:,.2f})")
        table([{**s, "arrives": fd(s["arrives"]), "basis": "estimate" if s["estimate"] else "tracked"} for s in q["short_parts"]],
              ["part_id", "short", "from_open_shipments", "buy_now", "buy_cost", "arrives", "basis"],
              ["Part", "Short", "Open shipments", "Buy now", "Cost $", "Arrives", "Basis"])
    if "split_option" in q:
        sp = q["split_option"]
        print(f"\nShip in two: {sp['first_qty']} delivered {fd(sp['first_delivery'])}, remaining {sp['rest_qty']} {fd(sp['rest_delivery'])}")


def cmd_shipments(e: Engine, as_json: bool):
    rows = [{"id": sh.id, "part_id": sh.part_id, "qty": sh.qty, "placed": fd(sh.placed), "status": e.shipment_status(sh),
             "carrier": sh.carrier or "-", "tracking": sh.tracking or "-",
             "arrives": fd(e.arrival(sh)) + ("" if sh.tracked else " (est.)")}
            for sh in sorted(e.shipments, key=e.arrival)]
    if as_json:
        print(json.dumps(e.to_record()["purchase_orders"], indent=2)); return
    table(rows, ["id", "part_id", "qty", "placed", "status", "carrier", "tracking", "arrives"],
          ["ID", "Part", "Qty", "Placed", "Status", "Carrier", "Tracking", "Arrives"])


def get_tz(name: str, offset_min: int | None = None):
    """IANA time zone; falls back to a fixed offset where tz data is missing (e.g. some browsers)."""
    try:
        return ZoneInfo(name)
    except Exception:
        if offset_min is not None:
            return timezone(timedelta(minutes=offset_min))
        return datetime.now().astimezone().tzinfo


def main(argv=None):
    ap = argparse.ArgumentParser(description="Jarvis inventory & order-flow engine")
    ap.add_argument("--bom", default=str(HERE / "bom.json"))
    ap.add_argument("--state", help="control room export JSON (recommended)")
    ap.add_argument("--inventory", default=str(HERE / "inventory.csv"), help="fallback stock CSV when no --state")
    ap.add_argument("--tz", default="America/Chicago")
    ap.add_argument("--utc-offset-min", type=int, help="fallback UTC offset (minutes) if tz data is unavailable")
    ap.add_argument("--now", help="override current time, ISO (for testing)")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", parents=[common])
    sub.add_parser("queue", parents=[common])
    sub.add_parser("shipments", parents=[common])
    q = sub.add_parser("quote", parents=[common]); q.add_argument("drone"); q.add_argument("qty", type=int); q.add_argument("--due")
    c = sub.add_parser("curve", parents=[common]); c.add_argument("drone")
    sp = sub.add_parser("ship", help="add tracking to a shipment (splits it if --qty is smaller)")
    sp.add_argument("id", type=int); sp.add_argument("--qty", type=int); sp.add_argument("--carrier", default="")
    sp.add_argument("--tracking", required=True); sp.add_argument("--eta", required=True)
    rc = sub.add_parser("receive"); rc.add_argument("id", type=int)
    ao = sub.add_parser("add-order"); ao.add_argument("drone"); ao.add_argument("qty", type=int); ao.add_argument("--due")
    df = sub.add_parser("defect"); df.add_argument("part_id"); df.add_argument("qty", type=int)
    sub.add_parser("export")
    a = ap.parse_args(argv)

    tz = get_tz(a.tz, a.utc_offset_min)
    e = load(Path(a.bom), Path(a.state) if a.state else None, Path(a.inventory), tz)
    if a.now:
        e.now = parse_dt(a.now, tz) if ("+" in a.now or a.now.endswith("Z")) else datetime.fromisoformat(a.now).replace(tzinfo=tz)
    if a.cmd in ("quote", "curve", "add-order") and a.drone not in e.drones:
        sys.exit(f"Unknown drone {a.drone!r}. Options: {', '.join(e.drones)}")
    writes = a.cmd in ("ship", "receive", "add-order", "defect")
    if writes and not a.state:
        sys.exit("This command changes data; pass --state <control_room_export.json>.")

    if a.cmd == "status": cmd_status(e, a.json)
    elif a.cmd == "queue": cmd_queue(e, a.json)
    elif a.cmd == "shipments": cmd_shipments(e, a.json)
    elif a.cmd == "quote": cmd_quote(e, a.drone, a.qty, a.due, a.json)
    elif a.cmd == "curve":
        cv = e.curve(a.drone)
        if a.json: print(json.dumps(cv, indent=2))
        else:
            print(f"\nDays to deliver vs order size: {e.drones[a.drone].name}")
            prev = None
            for p in cv:
                if p["days"] != prev:
                    print(f"  {p['qty']:>4}+ units -> {p['days']} days")
                    prev = p["days"]
    elif a.cmd == "ship":
        sh = e.add_tracking(a.id, a.carrier, a.tracking, a.eta, a.qty)
        tiers = e.snapshot()["drones"]
        print(f"Shipment {sh.id}: {sh.qty} x {sh.part_id} via {sh.carrier} {sh.tracking}, ETA {sh.eta}")
        for k, v in tiers.items():
            print(f"  {k:<12} on shelf {v['on_shelf']:>4} | confirmed {v['confirmed_with_tracking']:>4} | incl. untracked {v['including_untracked_pos']:>4}")
    elif a.cmd == "receive":
        sh = e.receive(a.id); print(f"Received {sh.qty} x {sh.part_id}")
    elif a.cmd == "add-order":
        nid = max([o.id for o in e.orders] + [0]) + 1
        e.orders.append(Order(nid, a.drone, a.qty, e.now, a.due))
        r = next(r for r in e.run()["res"] if r["order"].id == nid)
        print(f"Order {nid}: {a.qty} x {a.drone} -> delivery {fd(r['delivery'])}" + (f" ({'LATE' if r['late'] else 'on time'})" if a.due else ""))
    elif a.cmd == "defect":
        e.parts[a.part_id].defective += a.qty; print(f"{a.part_id}: defective {e.parts[a.part_id].defective}")
    elif a.cmd == "export":
        print(json.dumps(e.to_record(), indent=1))
    if writes:
        save(e, Path(a.state)); print(f"Saved {a.state} (load it into the control room with 'Load pasted JSON').")


if __name__ == "__main__":
    main()
