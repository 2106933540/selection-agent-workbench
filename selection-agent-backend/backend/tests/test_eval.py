"""评测集守门：18 条用例必须全部通过，防止后续迭代改坏核心链路。"""

from tests.eval.run_eval import run


def test_eval_suite_all_green():
    summary = run()
    failed = [result for result in summary["results"] if not result["passed"]]
    assert not failed, f"评测未通过：{[(r['id'], r['detail']) for r in failed]}"
    assert summary["pass_rate"] == 1.0
    assert summary["by_category"]["dirty"]["total"] == 3
    assert summary["by_category"]["normal"]["total"] == 13
