from datetime import timezone
from unittest.mock import Mock

import pytest

from handlers.leave_offset import FIELD, reconcile


@pytest.mark.parametrize("target,expected", [("2.5", 1550), ("0", 1800), ("9", 900), ("", None)])
def test_net_deduction_and_revoke(tmp_path, target, expected):
    api = Mock()
    detail = dict(status="COMPLETED", result="agree", originatorUserId="u", formComponentValues=[
        dict(id=FIELD, value=target),
        dict(componentType="DDHolidayField", value=["1970-01-01 00:01", "1970-01-01 00:02"],
             extValue={"key": "leave"})])
    api.get_process_instance.return_value = {"result": detail}
    api.list_vacation_records.return_value = [dict(recordId="r", userId="u", leaveCode="leave",
        leaveRecordType="leave", leaveStatus="success", startTime=60000, endTime=120000,
        recordNumPerHour=800)]
    quota = dict(userid="u", leave_code="leave", quota_cycle="cycle", start_time=0,
                 end_time=200000, quota_num_per_hour=1000, used_num_per_hour=800)
    api.get_vacation_quota.return_value = {"result": {"leave_quotas": [quota]}}
    ledger = tmp_path / "ledger"
    reconcile(api, "original", timezone.utc, ledger)
    reconcile(api, "original", timezone.utc, ledger)
    if expected is None:
        api.set_leave_quota_hours.assert_not_called()
        return
    api.set_leave_quota_hours.assert_called_once_with(quota, expected, "original")
    quota.update(quota_num_per_hour=expected, used_num_per_hour=0)
    detail.update(bizAction="REVOKE", mainProcessInstanceId="original")
    reconcile(api, "revocation", timezone.utc, ledger)
    api.set_leave_quota_hours.assert_called_with(quota, 1000, "revocation")
