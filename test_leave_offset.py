from datetime import timezone
from unittest.mock import Mock

import pytest

from handlers.leave_offset import FIELD, reconcile


@pytest.mark.parametrize("target,expected", [("2.5", 1550), ("0", 1800), ("8", 1000), ("9", 900), ("", None), ("fail", 1550)])
def test_net_deduction_and_revoke(tmp_path, target, expected):
    api = Mock()
    detail = dict(status="COMPLETED", result="agree", originatorUserId="u", formComponentValues=[
        dict(id=FIELD, value="2.5" if target == "fail" else target),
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
    def write(row, amount, reason):
        if target == "fail" and reason.endswith("实扣"):
            raise TimeoutError
        row["quota_num_per_hour"] = amount
    api.set_leave_quota_hours.side_effect = write
    if target == "fail":
        with pytest.raises(TimeoutError):
            reconcile(api, "original", timezone.utc, ledger)
        with pytest.raises(RuntimeError, match="待核对"):
            reconcile(api, "original", timezone.utc, ledger)
        assert api.set_leave_quota_hours.call_count == 2
        return
    reconcile(api, "original", timezone.utc, ledger)
    reconcile(api, "original", timezone.utc, ledger)
    if expected is None:
        api.set_leave_quota_hours.assert_not_called()
        return
    writes = [(c.args[1], c.args[2]) for c in api.set_leave_quota_hours.call_args_list]
    assert writes == [(1800, "original 补回")] + ([(expected, "original 实扣")] if target != "0" else [])
    quota.update(quota_num_per_hour=expected, used_num_per_hour=0)
    detail.update(bizAction="REVOKE", mainProcessInstanceId="original")
    reconcile(api, "revocation", timezone.utc, ledger)
    assert quota["quota_num_per_hour"] == 1000
