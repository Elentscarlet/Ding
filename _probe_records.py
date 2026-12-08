# -*- coding: utf-8 -*-
"""临时只读诊断：看奖励假期余额变更记录里有没有“请假抵扣差额”写入。"""
import json
import logging
from datetime import datetime, timedelta, timezone

from api import DingTalkApiClient
from config_loader import load_config

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("probe")
cfg = load_config("config.yaml")
api = DingTalkApiClient(cfg.dingtalk.client_id, cfg.dingtalk.client_secret,
                        cfg.approval.admin_user_id, logger)
tz = timezone(timedelta(hours=8))
user = "063409665921838379"
for code in ("a8ea7063-0f72-4f6b-a158-0a8982bd9a5b",):
    print("leaveCode", code)
    for r in api.list_vacation_records([user], code):
        if r.get("userId") != user:
            continue
        ts = r.get("gmtCreate") or r.get("startTime")
        try:
            when = datetime.fromtimestamp(int(ts) / 1000, tz)
        except (TypeError, ValueError):
            when = ts
        print(json.dumps({
            "when": str(when), "type": r.get("leaveRecordType"),
            "status": r.get("leaveStatus"), "hours": r.get("recordNumPerHour"),
            "reason": r.get("reason"), "start": r.get("startTime"),
            "end": r.get("endTime"), "remark": r.get("remark"),
        }, ensure_ascii=False))
