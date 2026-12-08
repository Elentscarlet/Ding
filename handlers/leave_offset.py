"""在同一假期周期先补回套件扣假，再按审批单填写的小时数扣除。"""
import json
import logging
import sqlite3
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from threading import Lock


FIELD = "TextField_83LK6HTXNC40"
PROCESS = "PROC-17DA98DD-3425-4487-8DC5-6EDDA49A7C85"
LOCK = Lock()
logger = logging.getLogger("dingtalk_stream_event.leave_offset")


def hundredths(value):
    hours = Decimal(str(value).strip())
    if not hours.is_finite() or hours < 0 or hours * 100 != (hours * 100).to_integral_value():
        raise ValueError("抵扣假期必须是非负小时数，最多两位小数")
    return int(hours * 100)


def reconcile(api, instance, tz, ledger=None):
    from handlers.approval_check_handler import index_components, parse_ext_value

    detail = api.get_process_instance(instance)["result"]
    if detail.get("status") != "COMPLETED" or str(detail.get("result")).lower() != "agree":
        logger.info("跳过扣假：审批未通过或未完成 | instanceId=%s | status=%s | result=%s",
                    instance, detail.get("status"), detail.get("result"))
        return
    action = detail.get("bizAction") or "NONE"
    fields = index_components(detail.get("formComponentValues"))
    value = (fields.get(FIELD) or fields.get("抵扣假期") or {}).get("value")
    supplied = value is not None and str(value).strip() != ""
    if action == "NONE" and not supplied:
        logger.info("抵扣假期为空，沿用套件扣假 | instanceId=%s", instance)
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
        if seen and seen[0] == 1:
            logger.info("跳过重复扣假事件：台账已完成 | instanceId=%s", instance)
            return
        if db.execute("SELECT 1 FROM adjustments WHERE user=? AND done<>1", (user,)).fetchone():
            raise RuntimeError("上次余额写入结果待核对，请检查抵扣台账")
        old = db.execute("SELECT code,cycle,SUM(delta) FROM adjustments WHERE root=? AND user=? GROUP BY code,cycle HAVING SUM(delta)<>0", (root,user)).fetchall()
        desired = 0
        target = 0
        native = 0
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
            native = abs(int(next(iter(rows.values()))["recordNumPerHour"]))
            desired = native - target
        elif old:
            code = old[0][0]
        else:
            logger.info("没有需撤回的扣假调整 | instanceId=%s | action=%s", instance, action)
            return
        if old and (len(old) != 1 or old[0][0] != code):
            raise RuntimeError("修正涉及多个假期账户，请人工核对")
        delta = desired - (old[0][2] if old else 0)
        logger.info("扣假调整计算 | instanceId=%s | rootId=%s | action=%s | leaveCode=%s | "
                    "本次计入套件扣除=%.2f小时 | 本次目标扣除=%.2f小时 | 额度净调整=%+.2f小时",
                    instance, root, action, code, native / 100, target / 100, delta / 100)
        if not delta and not native and not target:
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
        # 修正单先消除上一版调整，再补回本次套件扣除量。
        restored = total + target
        if restored != int(quota["quota_num_per_hour"]):
            step = "补回" if supplied and action != "REVOKE" else "撤回调整"
            logger.info("开始%s | instanceId=%s | 调整后总额度=%.2f小时", step, instance, restored / 100)
            api.set_leave_quota_hours(quota, restored, instance + " " + step)
            logger.info("%s写入成功 | instanceId=%s", step, instance)
        if target:
            # -1 表示补回步骤完成，实际扣除尚未确认。写入结果不明时保留现场。
            db.execute("UPDATE adjustments SET done=-1 WHERE event=?", (instance,))
            db.commit()
            current = api.get_vacation_quota(user, code)["result"]["leave_quotas"]
            current = [q for q in current if q["userid"] == user and q["leave_code"] == code
                       and str(q["quota_cycle"]) == str(quota["quota_cycle"])
                       and q["start_time"] == quota["start_time"] and q["end_time"] == quota["end_time"]]
            if len(current) != 1 or int(current[0]["quota_num_per_hour"]) != restored:
                raise RuntimeError("补回后额度与预期不符，请核对抵扣台账")
            if total < int(current[0]["used_num_per_hour"]):
                raise ValueError("补回后可用余额不足，请核对抵扣台账")
            logger.info("开始实扣 | instanceId=%s | 实扣=%.2f小时", instance, target / 100)
            api.set_leave_quota_hours(current[0], total, instance + " 实扣")
        db.execute("UPDATE adjustments SET done=1 WHERE event=?", (instance,))
        db.commit()
        logger.info("扣假调整完成，台账已保存 | instanceId=%s | 调整后总额度=%.2f小时", instance, total / 100)
