"""Deterministic CN7 maintenance planning. An adapter may collect inputs; it cannot supply rules."""
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

MANUAL_ID = "CN7_2025_ko_KR"
VARIANTS = {"Smartstream G1.6": "IVT", "1.6 LPI": "자동변속기"}


@dataclass(frozen=True)
class Vehicle:
    manufacturer: str
    model: str
    model_year: int
    engine: str | None
    transmission: str | None
    manual_id: str | None
    equipment: dict[str, bool] = field(default_factory=dict)


@dataclass(frozen=True)
class Point:
    odometer_km: int | None = None
    on: date | None = None


@dataclass(frozen=True)
class History:
    state: str = "unknown"
    item_key: str | None = None
    action: str | None = None
    last_periodic: Point | None = None
    initial_completed: bool | None = None


@dataclass(frozen=True)
class Request:
    vehicle: Vehicle
    item_key: str
    action: str
    current: Point
    baseline: Point = Point()
    history: History = History()
    conditions: dict[int, bool] = field(default_factory=dict)
    tire_manufacture_date: date | None = None


def valid_point(point):
    return (isinstance(point,Point)
            and (point.odometer_km is None or type(point.odometer_km) is int and point.odometer_km >= 0)
            and (point.on is None or type(point.on) is date))


def after(point, limit):
    return any(a is not None and b is not None and a>b
               for a,b in ((point.odometer_km,limit.odometer_km),(point.on,limit.on)))


def add_months(day, months):
    year, month = divmod(day.year*12+day.month-1+months,12)
    return date(year,month+1,min(day.day,monthrange(year,month+1)[1]))


class MaintenanceEngine:
    def __init__(self, directory):
        def load(filename):
            raw=(Path(directory)/filename).read_bytes()
            if sha256(raw).hexdigest()!=locks.get(filename):
                raise ValueError("Unapproved source file: "+filename)
            return json.loads(raw.decode("utf-8-sig"))

        lock_path=Path(__file__).with_name("maintenance_source_lock.json")
        locks=json.loads(lock_path.read_text("utf-8-sig"))
        self.rules=load("maintenance_rules.json")["rules"]
        self.condition_ids={c["condition_id"] for c in load("maintenance_conditions.json")["conditions"]}
        page_map=load("manual_page_map.json")
        self.manual_sha=page_map["sha256"]
        self.items = {}
        for rule in self.rules:
            self.items.setdefault(rule["item_key"],[]).append(rule)

    def evaluate(self, req):
        def result(status, reason=None, **data):
            return {"status":status,"reason":reason,"item_key":req.item_key,"requested_action":req.action,
                    "manual_id":MANUAL_ID,"manual_sha256":self.manual_sha,**data}

        v=req.vehicle
        if (v.manufacturer,v.model,v.model_year)!=("현대자동차","아반떼 CN7",2025):
            return result("unsupported","unsupported_vehicle")
        if not all((v.engine,v.transmission,v.manual_id)):
            return result("needs_input","vehicle_specification_required")
        if VARIANTS.get(v.engine)!=v.transmission or v.manual_id!=MANUAL_ID:
            return result("unsupported","vehicle_specification_mismatch")
        if req.item_key not in self.items:
            return result("unsupported","unsupported_item")
        if not req.action or any(type(k) is not int or k not in self.condition_ids or type(val) is not bool
                                 for k,val in req.conditions.items()):
            return result("invalid","invalid_conditions_or_action")
        if any(type(k) is not str or type(val) is not bool for k,val in v.equipment.items()):
            return result("invalid","invalid_equipment")
        h=req.history
        if (h.state not in {"unknown","never","recorded"} or
                h.initial_completed is not None and type(h.initial_completed) is not bool or
                (h.last_periodic is not None)!=(h.state=="recorded") or
                h.state!="recorded" and h.initial_completed is not None):
            return result("invalid","invalid_history_state")
        if h.state=="recorded" and (h.item_key,h.action)!=(req.item_key,req.action):
            return result("invalid","history_item_or_action_mismatch")
        points=[req.current,req.baseline]+([h.last_periodic] if h.last_periodic is not None else [])
        if not all(valid_point(point) for point in points):
            return result("invalid","invalid_date_or_odometer")
        if after(req.baseline,req.current) or (h.last_periodic is not None and
                (after(h.last_periodic,req.current) or after(req.baseline,h.last_periodic))):
            return result("invalid","chronology_or_odometer_out_of_range")
        if req.tire_manufacture_date is not None and (type(req.tire_manufacture_date) is not date or
                req.current.on is not None and req.tire_manufacture_date>req.current.on):
            return result("invalid","invalid_tire_manufacture_date")

        eligible=[r for r in self.items[req.item_key] if v.engine in r["engines"]
                  and r["transmission"] in {None,v.transmission}]
        if not eligible:
            return result("unsupported","item_not_applicable_to_specification")
        transmission_fluid = req.item_key in {"ivt_fluid", "at_fluid"}
        if transmission_fluid and req.action in {"inspect", "replace", "no_periodic_service"}:
            severe_replacement = next(r for r in eligible if r["regime"]=="severe")
            conditions = severe_replacement["condition_ids"]
            severe_applies = any(req.conditions.get(k) is True for k in conditions)
            unknown = [k for k in conditions if k not in req.conditions]
            if not severe_applies and unknown:
                return result("needs_input", "item_specific_conditions_required", condition_ids=unknown,
                              rules=[self.reference(r) for r in eligible])
            if severe_applies and req.action!="replace":
                return result("no_applicable_schedule",
                              "no_separate_severe_inspection_schedule" if req.action=="inspect"
                              else "normal_no_periodic_service_does_not_apply",
                              related_replacement_rule=self.reference(severe_replacement))
        candidates=[r for r in eligible if req.action in r["maintenance_actions"]]
        # Baseline no-periodic rules can supply the default for inspection/replacement.
        if req.action in {"inspect","replace"}:
            candidates.extend(r for r in eligible if "no_periodic_service" in r["maintenance_actions"]
                              and r not in candidates)
        # Severe air filter explicitly has a condition-based replace-if-needed rule.
        if (req.item_key,req.action)==("engine_air_filter","replace"):
            candidates.extend(r for r in eligible if r["regime"]=="severe")
        blocked=[r for r in candidates if r["verification_status"]!="verified" or r["calculation_blocked"]]
        if blocked:
            return result("blocked","unresolved_source_conflict",rules=[self.reference(r) for r in blocked],
                          required=["manufacturer_clarification_of_interval_relationship"])
        if not candidates:
            return result("unsupported","unsupported_action_for_item")

        severe=[r for r in candidates if r["regime"]=="severe"]
        matched=[r for r in severe if any(req.conditions.get(k) is True for k in r["condition_ids"])]
        missing=sorted({k for r in severe if r not in matched for k in r["condition_ids"] if k not in req.conditions})
        if missing:
            cites=[self.reference(r) for r in candidates]
            return result("needs_input","item_specific_conditions_required",condition_ids=missing,rules=cites)
        selected=matched+[r for r in candidates if r["regime"]!="severe"
                           and (not matched or r["regime"]!="normal")]
        tasks=[]
        for rule in selected:
            schedule=rule["schedule"]
            if rule["equipment_scope"] and not rule["transmission"] and req.item_key!="brake_fluid":
                if req.item_key not in v.equipment:
                    tasks.append({**self.reference(rule),"status":"needs_input","required":["equipment."+req.item_key]})
                    continue
                if not v.equipment[req.item_key]:
                    continue
            schedules=schedule["schedules"] if schedule["mode"]=="parallel" else [schedule]
            tasks.extend({**self.reference(rule),**self.calculate(req,s)} for s in schedules)
        if not tasks:
            return result("unsupported","equipment_not_fitted")
        if transmission_fluid:
            for task in tasks:
                if task["status"]=="no_periodic_interval":
                    task["covered_actions"] = ([req.action] if req.action in {"inspect","replace"}
                                               else ["inspect","replace"])
        task_statuses={task["status"] for task in tasks}
        status="invalid" if "invalid" in task_statuses else "needs_input" if "needs_input" in task_statuses else "evaluated"
        return result(status,tasks=tasks)

    @staticmethod
    def reference(rule):
        return {"rule_id":rule["rule_id"],"sources":rule["sources"],"regime":rule["regime"],
                "maintenance_actions":rule["maintenance_actions"],"schedule":rule["schedule"],
                "condition_ids":rule["condition_ids"],"exceptions":rule.get("exceptions"),
                "eligibility_note":rule.get("eligibility_note"),"equipment_scope":rule.get("equipment_scope")}

    @staticmethod
    def calculate(req,schedule):
        mode=schedule["mode"]
        h=req.history
        if mode in {"daily_before_driving","condition_based","no_periodic_interval"}:
            return {"status":mode,"trigger":schedule.get("trigger")}
        if mode=="one_time":
            if schedule.get("anchor")!="tire_manufacture_date":
                raise ValueError("Unknown one-time anchor")
            anchor=Point(on=req.tire_manufacture_date)
            anchor_name="tire_manufacture_date"
        elif h.state=="unknown":
            return {"status":"needs_input","required":["history.state"]}
        else:
            if mode=="staged":
                if h.state=="recorded" and h.initial_completed is not True:
                    return {"status":"needs_input","required":["history.initial_completed"]}
                schedule=schedule["repeat"] if h.state=="recorded" else schedule["initial"]
            anchor=h.last_periodic if h.state=="recorded" else req.baseline
            anchor_name="last_periodic" if h.state=="recorded" else "vehicle_baseline"
        km, months=schedule["distance_km"],schedule["months"]
        if km is not None and months is not None and schedule["combine"]!="first_due":
            raise ValueError("Unknown dual-axis schedule")
        missing=[]
        for interval,current,base,field in ((km,req.current.odometer_km,anchor.odometer_km,"odometer_km"),
                                               (months,req.current.on,anchor.on,"on")):
            if interval is not None:
                if current is None: missing.append("current."+field)
                if base is None: missing.append(anchor_name if mode=="one_time" else anchor_name+"."+field)
        if missing:
            return {"status":"needs_input","required":missing}
        due_km=anchor.odometer_km+km if km is not None else None
        try:
            due_on=add_months(anchor.on,months) if months is not None else None
        except (ValueError,OverflowError):
            return {"status":"invalid","reason":"calendar_result_out_of_range"}
        left_km=due_km-req.current.odometer_km if due_km is not None else None
        left_days=(due_on-req.current.on).days if due_on is not None else None
        remaining={"distance":left_km,"calendar":left_days}
        reached=[axis for axis,value in remaining.items() if value is not None and value<=0]
        overdue=any(value is not None and value<0 for value in remaining.values())
        return {"status":"overdue" if overdue else "due" if reached else "upcoming",
                "due_odometer_km":due_km,"due_date":due_on.isoformat() if due_on else None,
                "remaining_km":left_km,"remaining_days":left_days,"overdue":overdue,"reached_axes":reached,
                "selected_schedule":schedule,"anchor":anchor_name}


