"""按请假流水与抵扣小时数之差调整同一假期周期的额度。"""
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from threading import Lock


FIELD = "TextField_83LK6HTXNC40"
PROCESS = "PROC-17DA98DD-3425-4487-8DC5-6EDDA49A7C85"
LOCK = Lock()


def hundredths(value):
    hours = Decimal(str(value).strip())
    if not hours.is_finite() or hours < 0 or hours * 100 != (hours * 100).to_integral_value():
        raise ValueError("抵扣假期必须是非负小时数，最多两位小数")
    return int(hours * 100)


def reconcile(api, instance, tz, ledger=None):
    from handlers.approval_check_handler import index_components, parse_ext_value

    detail = api.get_process_instance(instance)["result"]
    if detail.get("status") != "COMPLETED" or str(detail.get("result")).lower() != "agree":
        return
    action = detail.get("bizAction") or "NONE"
    fields = index_components(detail.get("formComponentValues"))
    value = (fields.get(FIELD) or fields.get("抵扣假期") or {}).get("value")
    supplied = value is not None and str(value).strip() != ""
    if action == "NONE" and not supplied:
        return
    if action not in ("NONE", "MODIFY", "REVOKE"):
        raise ValueError("未知请假审批动作")
    root = detail.get("mainProcessInstanceId") or instance
    user = detail["originatorUserId"]
    path = ledger or Path(__file__).resolve().parents[1] / "leave_offsets.sqlite3"
    with LOCK, closing(sqlite3.connect(path, timeout=30)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS adjustments (event TEXT PRIMARY KEY, root TEXT, user TEXT, code TEXT, cycle TEXT, delta INTEGER, done INTEGER)")
        db.execute("BEGIN IMMEDIATE")
        seen = db.execute("SELECT done FROM adjustments WHERE event=?", (instance,)).fetchone()
        if seen and seen[0]:
            return
        if db.execute("SELECT 1 FROM adjustments WHERE user=? AND done=0", (user,)).fetchone():
            raise RuntimeError("上次余额写入结果待核对，请检查抵扣台账")
        old = db.execute("SELECT code,cycle,SUM(delta) FROM adjustments WHERE root=? AND user=? GROUP BY code,cycle HAVING SUM(delta)<>0", (root,user)).fetchall()
        desired = 0
        if supplied and action != "REVOKE":
            target = hundredths(value)
            holiday = fields.get("DDHolidayField") or fields["DDHolidayField-J2BWEN12"]
            ext = parse_ext_value(holiday)
            code = ext["key"]
            interval = holiday["value"]
            if isinstance(interval, str):
                interval = json.loads(interval)
            start, end = [int(datetime.fromisoformat(v).replace(tzinfo=tz).timestamp()*1000) for v in interval[:2]]
            rows = {r["recordId"]: r for r in api.list_vacation_records([user], code)
                    if r.get("userId") == user and r.get("leaveCode") == code
                    and r.get("leaveRecordType") == "leave" and r.get("leaveStatus") == "success"
                    and int(r["startTime"]) == start and int(r["endTime"]) == end}
            if len(rows) != 1:
                raise RuntimeError("未找到唯一匹配的已扣假流水")
            desired = abs(int(next(iter(rows.values()))["recordNumPerHour"])) - target
        elif old:
            code = old[0][0]
        else:
            return
        if old and (len(old) != 1 or old[0][0] != code):
            raise RuntimeError("修正涉及多个假期账户，请人工核对")
        delta = desired - (old[0][2] if old else 0)
        if not delta:
            return
        quotas = api.get_vacation_quota(user, code)["result"]["leave_quotas"]
        matches = [q for q in quotas if q["userid"] == user and q["leave_code"] == code
                   and (str(q["quota_cycle"]) == old[0][1] if old else int(q["start_time"]) <= start <= int(q["end_time"]))]
        if len(matches) != 1:
            raise RuntimeError("无法定位唯一假期额度周期")
        quota = matches[0]
        total = int(quota["quota_num_per_hour"]) + delta
        if total < int(quota["used_num_per_hour"]):
            raise ValueError("可用假期余额不足")
        db.execute("INSERT INTO adjustments VALUES (?,?,?,?,?,?,0)", (instance,root,user,code,str(quota["quota_cycle"]),delta))
        db.commit()
        api.set_leave_quota_hours(quota, total, instance)
        db.execute("UPDATE adjustments SET done=1 WHERE event=?", (instance,))
        db.commit()
