# -*- coding: utf-8 -*-
"""临时只读诊断：列出今天请假实例的 create/finish 时间与关键字段。"""
import json
import logging
from datetime import datetime, timedelta, timezone

from api import DingTalkApiClient
from config_loader import load_config
from handlers import leave_offset
from handlers.approval_check_handler import index_components

logging.basicConfig(level=logging.ERROR)
logger = logging.getLogger("probe")
cfg = load_config("config.yaml")
api = DingTalkApiClient(cfg.dingtalk.client_id, cfg.dingtalk.client_secret,
                        cfg.approval.admin_user_id, logger)
tz = timezone(timedelta(hours=8))


def fmt(v):
    if not v:
        return None
    if isinstance(v, str):
        return v
    return datetime.fromtimestamp(int(v) / 1000, tz).strftime("%m-%d %H:%M:%S")


ids = [
    "uJJwz2oDTaqyYfqE948TKA02991796351878",
    "2OxqfnWdQHeU4mrtTDa_-w02991796352005",
    "ANyYdGnQRz-CDziEmQlx3g02991796352238",
    "forsxQPwTiygTcs4KHwxFg02991796352301",
    "SI5Vil0CR_W0EzCTnpgI8A02991796352841",
    "5YGrCm7ARYiKSwUVG9BK8A02991796352921",
]
for iid in ids:
    d = api.get_process_instance(iid)["result"]
    f = index_components(d.get("formComponentValues"))
    off = (f.get(leave_offset.FIELD) or {}).get("value")
    hol = f.get("DDHolidayField") or {}
    ext = json.loads(hol.get("extValue") or "{}")
    val = hol.get("value")
    if isinstance(val, str):
        val = json.loads(val)
    print(iid[:12], "| create", fmt(d.get("createTime")),
          "| finish", fmt(d.get("finishTime")),
          "| action", d.get("bizAction"), "| main", (d.get("mainProcessInstanceId") or "")[:12],
          "| 抵扣", off, "| leave", val[:2], "| extHours", ext.get("durationInHour"),
          "| originHours", ext.get("originDurationInHour"))
