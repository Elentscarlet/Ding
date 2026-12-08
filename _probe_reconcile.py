# -*- coding: utf-8 -*-
"""临时只读诊断：完整走一遍 reconcile 的读取步骤，不写任何余额。"""
import json
import logging
import sys
from datetime import datetime, timedelta, timezone

from api import DingTalkApiClient
from config_loader import load_config
from handlers import leave_offset
from handlers.approval_check_handler import index_components, parse_ext_value

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("probe")
cfg = load_config("config.yaml")
api = DingTalkApiClient(cfg.dingtalk.client_id, cfg.dingtalk.client_secret,
                        cfg.approval.admin_user_id, logger)
tz = timezone(timedelta(hours=8))
instance = sys.argv[1]

detail = api.get_process_instance(instance)["result"]
print("status=", detail.get("status"), "result=", detail.get("result"),
      "bizAction=", detail.get("bizAction"),
      "main=", detail.get("mainProcessInstanceId"))
fields = index_components(detail.get("formComponentValues"))
value = (fields.get(leave_offset.FIELD) or fields.get("抵扣假期") or {}).get("value")
supplied = value is not None and str(value).strip() != ""
print("抵扣字段命中:", bool(fields.get(leave_offset.FIELD)),
      "| value=", repr(value), "| supplied=", supplied)
action = detail.get("bizAction") or "NONE"
if action == "NONE" and not supplied:
    print(">>> 会在这里静默 return（不触发）")
    raise SystemExit

target = leave_offset.hundredths(value)
holiday = fields.get("DDHolidayField") or fields.get("DDHolidayField-J2BWEN12")
ext = parse_ext_value(holiday)
code = ext.get("key")
interval = holiday["value"]
if isinstance(interval, str):
    interval = json.loads(interval)
start, end = [int(datetime.fromisoformat(v).replace(tzinfo=tz).timestamp() * 1000)
              for v in interval[:2]]
print("target=", target, "| code=", code, "| start/end=", start, end)

records = api.list_vacation_records([detail["originatorUserId"]], code)
print("该假期类型记录总数:", len(records))
rows = {r["recordId"]: r for r in records
        if r.get("userId") == detail["originatorUserId"]
        and r.get("leaveCode") == code
        and r.get("leaveRecordType") == "leave"
        and r.get("leaveStatus") == "success"
        and int(r["startTime"]) == start and int(r["endTime"]) == end}
print("精确匹配的请假流水:", len(rows))
for r in records:
    if r.get("leaveRecordType") == "leave":
        print("   record:", r.get("recordId"), "| type=", r.get("leaveRecordType"),
              "| status=", r.get("leaveStatus"),
              "| start=", r.get("startTime"), "| end=", r.get("endTime"),
              "| hours=", r.get("recordNumPerHour"))
if not rows:
    print(">>> 会抛 RuntimeError: 未找到唯一匹配的已扣假流水")
    raise SystemExit
native = abs(int(next(iter(rows.values()))["recordNumPerHour"]))
print("native=", native, "| delta=", native - target)

quotas = api.get_vacation_quota(detail["originatorUserId"], code)["result"]["leave_quotas"]
for q in quotas:
    print("quota:", {k: q.get(k) for k in
                     ("userid", "leave_code", "quota_cycle", "start_time", "end_time",
                      "quota_num_per_hour", "used_num_per_hour")})
matches = [q for q in quotas if q["userid"] == detail["originatorUserId"]
           and q["leave_code"] == code
           and int(q["start_time"]) <= start <= int(q["end_time"])]
print("匹配周期数:", len(matches))
if len(matches) == 1:
    q = matches[0]
    total = int(q["quota_num_per_hour"]) + (native - target)
    print("将写: 补回=", total + target, "实扣=", total,
          "| used=", q["used_num_per_hour"], "| 余额够用=",
          total >= int(q["used_num_per_hour"]))
