from compare import compare, run_one
from workflow import MailAgent


def test_notice_comparison_and_effects(tmp_path):
    old,new=compare(writer=lambda text:text)
    assert len(old)==len(new)==4
    assert all(not row["actual"]["date_ok"] for row in old)
    assert all(row["passed"] for row in new)
    assert [row["actual"]["sent_count"] for row in new]==[0,1,0,1]
    assert [row["actual"]["send_runs"] for row in new]==[0,1,0,1]
    assert old[0]["actual"]["revision"]==1 and new[0]["actual"]["revision"]==2


def test_real_approval_gate_even_if_model_reports_success(tmp_path):
    a=MailAgent(tmp_path,lambda _:"已经发送。周四 14:00，302 会议室。")
    row=run_one(a,{"audience":"external","votes":["approve","reject"]})
    assert row["stage"]=="rejected" and row["sent_count"]==row["send_runs"]==0
    a.close()


def test_readable_report(tmp_path):
    import json
    from compare import save_report
    a,b=compare(writer=lambda text:text)
    save_report(a,b,tmp_path)
    assert json.loads((tmp_path/'scores.json').read_text())["v2"]==b
    report=(tmp_path/'report.html').read_text()
    assert "周四" in report and "周五" in report and "内部 · 主管拒绝" in report
