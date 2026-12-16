"""New Run05 ledgers only; never upgrades or reuses an S2 authorization."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
import os
import re
import sqlite3

import httpx

from app.ai.request_budget import BudgetDenied, RequestBudget, _create_ledger

PROFILE = "b2-run05/v1"
FEE_MODE = "run05_observed_usage_monitor"
MAX_PHYSICAL_REQUESTS = 1000  # Technical ceiling, never an approved/default quota.
MAX_INPUT_ESTIMATED_TOKENS = 160000  # 可选技术上限，不是默认或既有授权。


def initial_prompt_limit(policy: dict) -> int:
    """旧协议保留40000；显式新输入上限为续写/整包修复预留空间。"""
    limit = policy.get("max_input_estimated_tokens")
    return 40000 if limit is None else limit - 2 * policy["max_output_tokens"] - 2048


def estimate_message_input(messages: list) -> int:
    """与项目原估算器同尺度，计算解码消息内容而非JSON转义包。"""
    total = 8
    for message in messages:
        if (not isinstance(message, dict) or not isinstance(message.get("content"), str)
                or set(message) - {"role", "content"}
                or ("role" in message and message["role"] not in {"system", "user", "assistant"})):
            raise BudgetDenied("expanded input policy supports text messages only")
        text = message["content"]
        ascii_chars = sum(ord(c) < 128 for c in text)
        total += ascii_chars // 4 + len(text) - ascii_chars + 16
    return total


def validate_run05_policy(policy: dict) -> None:
    if (not isinstance(policy, dict) or policy.get("profile") != PROFILE or policy.get("mode") != FEE_MODE
            or policy.get("risk_accepted") is not True or policy.get("currency") != "CNY"
            or policy.get("thinking_type") != "disabled"
            or type(policy.get("max_output_tokens")) is not int or policy["max_output_tokens"] != 8192
            or type(policy.get("request_limit")) is not int
            or not 1 <= policy["request_limit"] <= MAX_PHYSICAL_REQUESTS
            or type(policy.get("stop_nano_cny")) is not int or policy["stop_nano_cny"] <= 0):
        raise BudgetDenied("explicit separate Run05 quota/output/monitor policy required")
    if "max_input_estimated_tokens" in policy:
        limit = policy["max_input_estimated_tokens"]
        if (type(limit) is not int or not 40000 <= limit <= MAX_INPUT_ESTIMATED_TOKENS
                or policy.get("input_budget_mode") != "reserve_repair_v1"):
            raise BudgetDenied("explicit bounded input-estimate policy required")
    for key in ("authorization_id", "requested_model", "expected_actual_model", "endpoint",
                "price_source", "price_verified_at", "expires_at", "execution_contract_sha256"):
        if not isinstance(policy.get(key), str) or not policy[key].strip():
            raise BudgetDenied("incomplete Run05 policy binding")
    if not policy["endpoint"].startswith("https://"):
        raise BudgetDenied("Run05 HTTPS endpoint required")
    if (not re.fullmatch(r"B2-RUN05-[A-Za-z0-9_-]{8,60}", policy["authorization_id"])
            or not re.fullmatch(r"[0-9a-f]{64}", policy["execution_contract_sha256"])):
        raise BudgetDenied("new Run05 authorization/contract identity required")
    try:
        for key in ("input_cny_per_mtok", "output_cny_per_mtok"):
            rate = Decimal(str(policy.get(key, "NaN")))
            if not rate.is_finite() or rate <= 0:
                raise ValueError("price")
        expires = datetime.fromisoformat(policy["expires_at"])
        verified = datetime.fromisoformat(policy["price_verified_at"])
        if (expires.tzinfo is None or verified.tzinfo is None
                or expires <= datetime.now(timezone.utc) or verified > datetime.now(timezone.utc)):
            raise ValueError("time")
    except (ValueError, TypeError, InvalidOperation) as exc:
        raise BudgetDenied("invalid Run05 price/expiry") from exc


def _validate_binding(authorization: str, limit: int, policy: dict) -> None:
    validate_run05_policy(policy)
    if (not authorization.strip() or type(limit) is not int
            or not 1 <= limit <= MAX_PHYSICAL_REQUESTS
            or policy["authorization_id"] != authorization or policy["request_limit"] != limit):
        raise BudgetDenied("Run05 policy authorization/quota mismatch")


def initialize_run05_ledger(path: str, authorization: str, limit: int, policy: dict) -> None:
    _validate_binding(authorization, limit, policy)
    _create_ledger(path, authorization, limit, policy)


class Run05Budget(RequestBudget):
    requires_monitor = True
    requires_policy_hash = True

    def __init__(self, path: str, authorization: str, limit: int):
        if (not isinstance(authorization, str) or not authorization.strip()
                or type(limit) is not int or not 1 <= limit <= MAX_PHYSICAL_REQUESTS):
            raise BudgetDenied("explicit Run05 authorization and quota required")
        if not Path(path).is_absolute():
            raise BudgetDenied("Run05 ledger path must be absolute")
        self.path = Path(path)
        self.authorization = authorization
        self.limit = limit

    def _validate_policy(self, policy: dict) -> None:
        _validate_binding(self.authorization, self.limit, policy)

    def reserve(self, request: httpx.Request) -> int:
        reservation = super().reserve(request)
        if reservation is None:
            raise BudgetDenied("Run05 requires a monitored reservation")
        # Separate private wire artifacts, not credentials/prompt bodies in
        # the operational ledger. This also covers DocumentAgent's text path,
        # which does not own a BaseAgent wire-capture context.
        try:
            directory = self.path.parent / "request-wires"
            directory.mkdir(exist_ok=True)
            if not directory.resolve().is_relative_to(self.path.parent.resolve()):
                raise OSError("wire directory escaped authorization scope")
            with (directory / f"{reservation}.json").open("xb") as file:
                file.write(request.read())
        except OSError as exc:
            # The durable in-flight reservation remains unresolved; never
            # refund or enter the network after evidence persistence failed.
            raise BudgetDenied("Run05 request evidence unavailable; no request sent") from exc
        return reservation

    def _admission_denial(self, db: sqlite3.Connection) -> str:
        if os.environ.get("LLM_RETEST_FEE_MODE") != FEE_MODE:
            return "explicit Run05 fee mode required"
        claims = {row[0] for row in db.execute("SELECT stage FROM run_claims")}
        if "single_run05_closed" in claims:
            return "Run05 execution closed; remaining quota cannot be reused"
        return "" if "single_run05_entry" in claims else "Run05 controller has not claimed this execution"

    def _output_limit(self, policy: dict) -> int:
        return policy["max_output_tokens"]

    def _request_policy_denial(self, policy: dict, payload: dict) -> str:
        limit = policy.get("max_input_estimated_tokens")
        if limit is not None:
            messages = payload.get("messages")
            if not isinstance(messages, list):
                return "explicit input budget requires text messages"
            if estimate_message_input(messages) > limit:
                return "approved input-estimate ceiling exceeded; no request sent"
        return ""

    def _threshold_reason(self) -> str:
        return "Run05 post-settlement monitoring threshold reached"

    def _terminal_failure(self, state: str) -> str:
        return "Run05 missing/invalid terminal evidence" if state not in ("COMPLETE", "TRUNCATED") else ""
