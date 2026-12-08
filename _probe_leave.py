# -*- coding: utf-8 -*-
"""临时只读诊断：查看请假模板最近的审批实例表单结构。"""
import json
import logging
import time
from datetime import datetime, timedelta, timezone

from api import DingTalkApiClient
from config_loader import load_config

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("probe")
cfg = load_config("config.yaml")
api = DingTalkApiClient(cfg.dingtalk.client_id, cfg.dingtalk.client_secret,
                        cfg.approval.admin_user_id, logger)
process = "PROC-17DA98DD-3425-4487-8DC5-6EDDA49A7C85"
now = int(time.time() * 1000)
ids = api.list_process_instance_ids(process, now - 30 * 86400 * 1000, now,
                                    statuses=None, max_pages=10)
print("实例数:", len(ids))


def show(iid, dump=True):
    detail = api.get_process_instance(iid).get("result") or {}
    ct = detail.get("createTime")
    when = None
    if isinstance(ct, str) and ct.endswith("Z"):
        when = datetime.fromisoformat(ct.replace("Z", "+00:00"))
    elif ct:
        when = datetime.fromtimestamp(
            int(ct) / 1000, timezone(timedelta(hours=8)))
    print("=" * 90)
    print(iid, "|", when, "| status=", detail.get("status"),
          "| result=", detail.get("result"), "| bizAction=", detail.get("bizAction"),
          "| main=", detail.get("mainProcessInstanceId"),
          "| originator=", detail.get("originatorUserId"))
    for comp in detail.get("formComponentValues") or []:
        value = str(comp.get("value"))
        print("   ", repr(comp.get("id")), "|", repr(comp.get("name")),
              "|", comp.get("componentType"), "|", value[:160])
        if dump and comp.get("componentType") == "DDHolidayField":
            ext = comp.get("extValue")
            if isinstance(ext, str):
                ext = json.loads(ext)
            print("      ext.key=", ext.get("key"), "unit=", ext.get("unit"),
                  "durationInHour=", ext.get("durationInHour"))


for iid in ids[:6]:
    show(iid)
