"""
Offline Benchmark: Cross-File Bug Localization & Prompt Token Savings.

Evaluates Raw Diff Only vs. AST + MCP Call-Graph Lazy Context Slicing across
multi-module microservice regression cases where modifying a lower-level signature
or return contract breaks an upstream caller in another file.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

from codesentinel.agent.graph import CodeSentinelOrchestrator


@dataclass
class BugCase:
    case_id: str
    files: Dict[str, str]
    diff_text: str
    ground_truth_impacted_file: str


def build_benchmark_cases() -> List[BugCase]:
    base_padding = "\n".join(
        f"def unrelated_helper_{i}(x: int) -> int:\n    return x * {i} + 1\n"
        for i in range(1, 28)
    )
    return [
        BugCase(
            case_id="PR-101-auth-token-tuple",
            files={
                "services/token_codec.py": (
                    "def decode_jwt_claims(raw_token: str) -> tuple:\n"
                    "    parts = raw_token.split('.')\n"
                    "    return (parts[0], {'uid': parts[-1]})\n"
                ),
                "api/auth_middleware.py": (
                    "from services.token_codec import decode_jwt_claims\n\n"
                    "def authenticate_request(header: str) -> str:\n"
                    "    claims = decode_jwt_claims(header)\n"
                    "    return claims['uid']\n"
                ),
                "utils/legacy_math.py": base_padding,
                "utils/metrics_exporter.py": base_padding,
            },
            diff_text=(
                "--- a/services/token_codec.py\n"
                "+++ b/services/token_codec.py\n"
                "@@ -1,3 +1,3 @@\n"
                "-def decode_jwt_claims(raw_token: str) -> dict:\n"
                "+def decode_jwt_claims(raw_token: str) -> tuple:\n"
                "     parts = raw_token.split('.')\n"
                "     return (parts[0], {'uid': parts[-1]})\n"
            ),
            ground_truth_impacted_file="api/auth_middleware.py",
        ),
        BugCase(
            case_id="PR-102-billing-cents-division",
            files={
                "domain/currency.py": (
                    "def normalize_amount(cents: int) -> Optional[float]:\n"
                    "    if cents == 0:\n"
                    "        return None\n"
                    "    return cents / 100.0\n"
                ),
                "workers/invoice_job.py": (
                    "from domain.currency import normalize_amount\n\n"
                    "def render_invoice_line(cents: int) -> str:\n"
                    "    dollars = normalize_amount(cents)\n"
                    "    return f'${dollars:.2f}'\n"
                ),
                "utils/audit_logger.py": base_padding,
                "utils/report_formatter.py": base_padding,
            },
            diff_text=(
                "--- a/domain/currency.py\n"
                "+++ b/domain/currency.py\n"
                "@@ -1,4 +1,4 @@\n"
                " def normalize_amount(cents: int) -> Optional[float]:\n"
                "     if cents == 0:\n"
                "+        return None\n"
                "     return cents / 100.0\n"
            ),
            ground_truth_impacted_file="workers/invoice_job.py",
        ),
        BugCase(
            case_id="PR-103-cache-key-serializer",
            files={
                "storage/key_builder.py": (
                    "def build_shard_key(tenant_id: str, region: str) -> bytes:\n"
                    "    return f'{region}:{tenant_id}'.encode('utf-8')\n"
                ),
                "gateway/session_router.py": (
                    "from storage.key_builder import build_shard_key\n\n"
                    "def lookup_session(tenant_id: str) -> str:\n"
                    "    k = build_shard_key(tenant_id, 'ap-east')\n"
                    "    return 'prefix_' + k\n"
                ),
                "utils/telemetry_stub.py": base_padding,
                "utils/config_loader.py": base_padding,
            },
            diff_text=(
                "--- a/storage/key_builder.py\n"
                "+++ b/storage/key_builder.py\n"
                "@@ -1,2 +1,2 @@\n"
                "-def build_shard_key(tenant_id: str, region: str) -> str:\n"
                "+def build_shard_key(tenant_id: str, region: str) -> bytes:\n"
                "     return f'{region}:{tenant_id}'.encode('utf-8')\n"
            ),
            ground_truth_impacted_file="gateway/session_router.py",
        ),
    ]


def run_evaluation() -> dict:
    cases = build_benchmark_cases()
    raw_diff_hits = 0
    ast_mcp_hits = 0
    savings_list: List[float] = []

    for c in cases:
        # Baseline 1: Raw diff only knows the directly edited file, missing cross-file broken callers
        if c.ground_truth_impacted_file in c.diff_text:
            raw_diff_hits += 1

        # CodeSentinel: AST + MCP Call-Graph lazy slicing
        orch = CodeSentinelOrchestrator(c.files)
        st = orch.run(task_id=c.case_id, diff_text=c.diff_text)
        ranked_files = [u["file_path"] for u in st.upstream_callers] + [t["file_path"] for t in st.touched_symbols]
        if c.ground_truth_impacted_file in ranked_files[:3]:
            ast_mcp_hits += 1

        saving = 1.0 - (st.lazy_context_chars / max(st.full_repo_chars, 1))
        savings_list.append(saving)

    n = len(cases)
    return {
        "cases": n,
        "raw_diff_top3_acc": raw_diff_hits / n,
        "ast_mcp_top3_acc": ast_mcp_hits / n,
        "avg_token_reduction_pct": (sum(savings_list) / n) * 100.0,
    }


if __name__ == "__main__":
    summary = run_evaluation()
    print("=== CodeSentinel Fault-Localization & Context Efficiency Benchmark ===")
    print(f"Cross-File Bug Cases Evaluated : {summary['cases']}")
    print(f"Raw Diff Only Top-3 Accuracy   : {summary['raw_diff_top3_acc'] * 100:.1f}%")
    print(f"AST-MCP Lazy Top-3 Accuracy    : {summary['ast_mcp_top3_acc'] * 100:.1f}%")
    print(f"Avg Context Token Reduction    : {summary['avg_token_reduction_pct']:.1f}% vs. Full-Repo Context")
