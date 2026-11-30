# test_vacation_report.py
from datetime import date, datetime, timezone, timedelta
from unittest.mock import MagicMock

import pytest

from vacation_report import build_balance


# ---------- 固定时区与区间，避免依赖"今天" ----------
from datetime import datetime, timezone, timedelta
TZ = timezone(timedelta(hours=8))

start = datetime(2026, 1, 1, 0, 0, 0, tzinfo=TZ)
end   = datetime(2026, 11, 30, 23, 59, 59, tzinfo=TZ)
year  = 2026

@pytest.fixture
def records():
    """你贴的两条原始记录：1 条 revoke + 1 条 success。"""
    return [
        {   # revoke —— 应被忽略
            "recordId": "af446d60-59d5-4c4a-87f7-649f088e6809",
            "leaveViewUnit": "hour",
            "leaveRecordType": "leave",
            "gmtModified": 1795963034000,
            "recordNumPerHour": 600,
            "leaveReason": "",
            "leaveCode": "a8ea7063-0f72-4f6b-a158-0a8982bd9a5b",
            "startTime": 1795998600000,
            "endTime": 1796029200000,
            "leaveStatus": "revoke",
            "gmtCreate": 1795584886000,
            "userId": "0819350425691824",
        },
        {   # success —— 2026-11-19 09:50 ~ 18:20 = 8.5h，应计入
            "recordId": "12952d21-7551-4f13-9e78-aa8cb9fd5dda",
            "leaveViewUnit": "hour",
            "leaveRecordType": "leave",
            "gmtModified": 1794915599000,
            "recordNumPerHour": 600,
            "leaveReason": "",
            "leaveCode": "a8ea7063-0f72-4f6b-a158-0a8982bd9a5b",
            "startTime": 1795048200000,
            "endTime": 1795078800000,
            "leaveStatus": "success",
            "gmtCreate": 1794912371000,
            "userId": "0819350425691824",
        },
    ]


@pytest.fixture
def users():
    return [{"user_id": "0819350425691824", "name": "测试用户"}]


@pytest.fixture
def quotas():
    # 假设接口返回的初始额度（单位与 build_balance 内部一致，按小时）
    return {
                "end_time": 1827538639000,
                "leave_code": "a8ea7063-0f72-4f6b-a158-0a8982bd9a5b",
                "quota_cycle": "2026",
                "quota_id": "7d401983-6dfc-4a9b-96f0-e067ad61f794",
                "quota_num_per_hour": 6100,
                "start_time": 1796002639000,
                "used_num_per_hour": 1550,
                "userid": "0819350425691824"
            }

def test_build_balance_filters_revoke(users, quotas, records):

    result = build_balance(
        users, quotas, records, TZ,
        start, end, hours_per_day=6.0, year=year,
    )
