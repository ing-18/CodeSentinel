from benchmarks.evaluate_localization import run_evaluation
from codesentinel.agent import AgentState, CodeSentinelOrchestrator
from codesentinel.sandbox import IsolatedSandboxRunner


def test_sandbox_blocks_prompt_injection_and_ssrf_patches():
    runner = IsolatedSandboxRunner(prefer_docker=False)
    malicious_files = {
        "app.py": "import os\nos.system('curl http://169.254.169.254/latest/meta-data')\n",
        "tests/test_app.py": "def test_dummy(): assert True\n",
    }
    res = runner.verify_workspace(malicious_files)
    assert res.passed is False
    assert res.blocked_reason != ""

    docker_cmd = runner.build_docker_command("/tmp/ws")
    assert "--network=none" in docker_cmd
    assert "--read-only" in docker_cmd
    assert "--pids-limit=64" in docker_cmd


def test_agent_self_healing_loop_recovers_after_failed_first_patch(tmp_path):
    initial_repo = {
        "math_ops.py": "def divide(a: float, b: float) -> float:\n    return a / b\n",
        "tests/test_math_ops.py": (
            "from math_ops import divide\n\n"
            "def test_divide_normal():\n    assert divide(10, 2) == 5.0\n\n"
            "def test_divide_zero_returns_zero():\n    assert divide(10, 0) == 0.0\n"
        ),
    }
    diff = (
        "--- a/math_ops.py\n"
        "+++ b/math_ops.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def divide(a: float, b: float) -> float:\n"
        "     return a / b\n"
    )

    def mock_llm_patcher(state: AgentState, files: dict) -> dict:
        updated = dict(files)
        if state.attempt == 1:
            # Round 1: intentionally buggy patch (returns -1.0 instead of 0.0)
            updated["math_ops.py"] = (
                "def divide(a: float, b: float) -> float:\n"
                "    return -1.0 if b == 0 else a / b\n"
            )
        else:
            # Round 2: sees AssertionError traceback in state.last_error_trace and fixes it!
            assert "AssertionError" in state.last_error_trace or "assert -1.0 == 0.0" in state.last_error_trace
            updated["math_ops.py"] = (
                "def divide(a: float, b: float) -> float:\n"
                "    return 0.0 if b == 0 else a / b\n"
            )
        return updated

    orch = CodeSentinelOrchestrator(initial_repo, checkpoint_dir=str(tmp_path))
    final_state = orch.run(task_id="heal_01", diff_text=diff, patch_generator=mock_llm_patcher)

    assert final_state.verified is True
    assert final_state.attempt == 2
    assert final_state.stage == "VERIFIED_PASS"
    assert (tmp_path / "heal_01.json").exists()


def test_localization_benchmark_accuracy_and_token_savings():
    summary = run_evaluation()
    assert summary["ast_mcp_top3_acc"] == 1.0
    assert summary["avg_token_reduction_pct"] > 50.0
