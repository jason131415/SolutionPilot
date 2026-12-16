"""Opt-in retest physical-send budget; no business database or SDK retries.

A reservation is durably consumed BEFORE entering the sole HTTP transport.
Crash/connect failures retain the reservation (conservative, never refunded).
This is an application transport guarantee, not an OS egress security sandbox.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

import httpx

from app.ai.wire_audit import current_sink_meta, record_wire


class BudgetDenied(RuntimeError):
    """Fail closed; callers must not retry a budget/configuration denial."""

    def __init__(self, reason: str):
        # If the ledger is unavailable, rejection cannot be written there.
        # Preserve the reason in the operational log as well as the exception.
        logging.getLogger(__name__).warning("Provider request denied: %s", reason)
        super().__init__(reason)


def _validate(authorization: str, limit: int) -> None:
    if not authorization.strip() or not 1 <= limit <= 20:
        raise BudgetDenied("retest requires an authorization and a limit in 1..20")


def validate_fee_policy(policy: dict) -> None:
    """Explicit, immutable monitor policy; strict ledgers need no fee policy."""
    if policy.get("mode") != "observed_usage_monitor" or policy.get("risk_accepted") is not True:
        raise BudgetDenied("explicit observed usage risk acceptance required")
    if policy.get("currency") != "CNY" or policy.get("stop_nano_cny") != 700_000_000:
        raise BudgetDenied("monitor requires CNY 0.70 stop threshold")
    if "thinking_type" in policy and policy["thinking_type"] != "disabled":
        raise BudgetDenied("only explicit non-thinking retest policy supported")
    for key in ("input_cny_per_mtok", "output_cny_per_mtok"):
        rate = Decimal(str(policy.get(key, "NaN")))
        if not rate.is_finite() or rate <= 0:
            raise BudgetDenied("invalid conservative price")
    if not all(policy.get(k) for k in ("requested_model", "expected_actual_model", "endpoint", "price_source", "price_verified_at", "expires_at")):
        raise BudgetDenied("incomplete monitor price/model binding")
    expires = datetime.fromisoformat(policy["expires_at"])
    if expires.tzinfo is None or expires <= datetime.now(timezone.utc):
        raise BudgetDenied("monitor policy expired")


def initialize_ledger(path: str, authorization: str, limit: int = 20,
                      fee_policy: dict | None = None) -> None:
    """Explicit offline provisioning only; never overwrite/reinitialize a ledger."""
    _validate(authorization, limit)
    if fee_policy is not None:
        validate_fee_policy(fee_policy)
    _create_ledger(path, authorization, limit, fee_policy)


def _create_ledger(path: str, authorization: str, limit: int,
                   fee_policy: dict | None) -> None:
    """Shared storage primitive; callers validate their separate run contracts."""
    target = Path(path)
    if not target.is_absolute():
        raise BudgetDenied("retest ledger path must be absolute")
    # Exclusive creation: a second init cannot reset an existing authorization.
    with target.open("xb"):
        pass
    with closing(sqlite3.connect(target)) as db, db:
        db.execute("PRAGMA synchronous=FULL")
        db.executescript("""
            CREATE TABLE budget (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                authorization TEXT NOT NULL, ceiling INTEGER NOT NULL,
                used INTEGER NOT NULL DEFAULT 0 CHECK(used>=0 AND used<=ceiling)
            );
            CREATE TABLE events (
                id INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                outcome TEXT NOT NULL, reason TEXT NOT NULL,
                request_sha256 TEXT NOT NULL, metadata TEXT NOT NULL
            );
        """)
        db.execute("INSERT INTO budget VALUES (1, ?, ?, 0)", (authorization, limit))
        if fee_policy is not None:
            db.executescript("""
                CREATE TABLE fee_monitor (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1), policy TEXT NOT NULL,
                    total_nano_cny INTEGER NOT NULL DEFAULT 0 CHECK(total_nano_cny>=0),
                    inflight INTEGER, halted TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE settlements (
                    reservation_id INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    usage TEXT, cost_nano_cny INTEGER, actual_model TEXT,
                    http_status INTEGER, response_sha256 TEXT, error TEXT NOT NULL
                );
                CREATE TABLE response_evidence (
                    reservation_id INTEGER PRIMARY KEY,
                    finish_reason TEXT, finish_state TEXT NOT NULL,
                    terminal_choices TEXT NOT NULL
                );
                CREATE TABLE run_claims (stage TEXT PRIMARY KEY, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            """)
            db.execute("INSERT INTO fee_monitor(singleton,policy) VALUES(1,?)",
                       (json.dumps(fee_policy, sort_keys=True),))


class RequestBudget:
    requires_monitor = False
    requires_policy_hash = False

    def __init__(self, path: str, authorization: str, limit: int):
        _validate(authorization, limit)
        if not Path(path).is_absolute():
            raise BudgetDenied("retest ledger path must be absolute")
        self.path = Path(path)
        self.authorization = authorization
        self.limit = limit

    def _validate_policy(self, policy: dict) -> None:
        validate_fee_policy(policy)

    def _output_limit(self, policy: dict) -> int:
        return 4096

    def _threshold_reason(self) -> str:
        return "fee monitor CNY 0.70 threshold reached"

    def _terminal_failure(self, state: str) -> str:
        return "Malformed Provider finish_reason/choices evidence" if state == "INVALID" else ""

    def _admission_denial(self, db: sqlite3.Connection) -> str:
        return ""

    def _request_policy_denial(self, policy: dict, payload: dict) -> str:
        return ""

    def _connect(self):
        # rw refuses to create a missing ledger, including after file removal.
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=10)
        db.execute("PRAGMA synchronous=FULL")
        return db

    def reserve(self, request: httpx.Request) -> int | None:
        meta = current_sink_meta()
        # Never save credentials or prompt bodies to this operational ledger.
        metadata = {k: meta.get(k) for k in ("purpose", "agent_name", "task", "project_id", "agent_run_id")}
        metadata["endpoint"] = str(request.url.copy_with(query=None))
        metadata["method"] = request.method
        body = request.read()
        try:
            metadata["max_tokens"] = json.loads(body).get("max_tokens")
        except (ValueError, AttributeError):
            metadata["max_tokens"] = None
        digest = hashlib.sha256(body).hexdigest()
        denied = ""
        reservation = None
        try:
            with closing(self._connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                denied = self._admission_denial(db)
                row = db.execute("SELECT authorization, ceiling, used FROM budget WHERE singleton=1").fetchone()
                if row is None or row[:2] != (self.authorization, self.limit):
                    denied = "retest authorization/ceiling mismatch"
                elif row[2] >= row[1]:
                    denied = "retest physical request budget exhausted"
                monitored = db.execute("SELECT name FROM sqlite_master WHERE name='fee_monitor'").fetchone()
                if (self.requires_monitor or os.environ.get("LLM_RETEST_FEE_MODE") == "observed_usage_monitor") and not monitored:
                    denied = "required fee monitor missing"
                if monitored:
                    state = db.execute("SELECT policy,total_nano_cny,inflight,halted FROM fee_monitor WHERE singleton=1").fetchone()
                    if state is None:
                        denied = "fee monitor state missing"
                    else:
                        policy = json.loads(state[0])
                        self._validate_policy(policy)
                        expected_hash = os.environ.get("LLM_RETEST_FEE_POLICY_SHA256")
                        if self.requires_policy_hash and not expected_hash:
                            raise BudgetDenied("explicit fee policy identity required")
                        if expected_hash and hashlib.sha256(state[0].encode()).hexdigest() != expected_hash:
                            raise BudgetDenied("fee policy identity mismatch")
                        counts = db.execute("SELECT COUNT(*),COALESCE(SUM(cost_nano_cny),0) FROM settlements").fetchone()
                        reserved = db.execute("SELECT COUNT(*) FROM events WHERE outcome='reserved'").fetchone()[0]
                        if (row is None or reserved != row[2] or counts[0] + int(state[2] is not None) != row[2]
                                or counts[1] != state[1]):
                            raise BudgetDenied("fee/request ledger reconciliation mismatch")
                        if state[3]:
                            denied = "fee monitor stopped: " + state[3]
                        elif state[2] is not None:
                            denied = "fee monitor unresolved in-flight request; no parallel send"
                        elif state[1] >= policy["stop_nano_cny"]:
                            denied = self._threshold_reason()
                        else:
                            payload = json.loads(body)
                            allowed_fields = {"model", "messages", "temperature", "max_tokens", "stream", "stream_options"}
                            if policy.get("thinking_type") == "disabled":
                                allowed_fields.add("thinking")
                                if payload.get("thinking") != {"type": "disabled"}:
                                    denied = "fee monitor thinking mode mismatch"
                            if (str(request.url) != policy["endpoint"] or payload.get("model") != policy["requested_model"]
                                    or set(payload) - allowed_fields
                                    or type(payload.get("max_tokens")) is not int
                                    or not 1 <= payload["max_tokens"] <= self._output_limit(policy)):
                                denied = "fee monitor endpoint/model/request billing fields mismatch"
                            if not denied:
                                denied = self._request_policy_denial(policy, payload)
                if not denied:
                    db.execute("UPDATE budget SET used=used+1 WHERE singleton=1")
                event = db.execute(
                    "INSERT INTO events(outcome,reason,request_sha256,metadata) VALUES (?,?,?,?)",
                    ("denied" if denied else "reserved", denied or "pre-send; never refunded",
                     digest, json.dumps(metadata, ensure_ascii=False)),
                )
                if monitored and not denied:
                    reservation = event.lastrowid
                    db.execute("UPDATE fee_monitor SET inflight=? WHERE singleton=1", (reservation,))
                # Commit completes before transport entry. Failure here prevents sending.
        except (sqlite3.Error, OSError) as exc:
            raise BudgetDenied("retest ledger unavailable; no request sent") from exc
        if denied:
            raise BudgetDenied(denied)
        return reservation

    def settle(self, reservation: int, response: httpx.Response | None,
               failure: str = "") -> None:
        """Settle before another reservation can enter; missing usage is never zero."""
        usage = None
        cost = None
        actual = None
        digest = None
        finish_reason = None
        finish_state = "UNKNOWN"
        terminal_choices: list = []
        status = response.status_code if response is not None else None
        error = failure
        try:
            with closing(self._connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                state = db.execute("SELECT policy,inflight FROM fee_monitor WHERE singleton=1").fetchone()
                if state is None or state[1] != reservation:
                    raise BudgetDenied("fee settlement reservation mismatch")
                policy = json.loads(state[0])
                if not error:
                    try:
                        if response is None:
                            raise ValueError("missing response")
                        raw = response.read()
                        digest = hashlib.sha256(raw).hexdigest()
                        if response.headers.get("content-type", "").startswith("text/event-stream"):
                            lines = [line[5:].strip() for line in raw.decode().splitlines() if line.startswith("data:")]
                            if not lines or lines[-1] != "[DONE]":
                                raise ValueError("incomplete SSE")
                            chunks = [json.loads(line) for line in lines if line != "[DONE]"]
                            finish_reason, finish_state, terminal_choices = response_finish(chunks, stream=True)
                            models = {chunk.get("model") for chunk in chunks if chunk.get("model")}
                            if models != {policy["expected_actual_model"]}:
                                raise ValueError("SSE model mismatch")
                            data = next(chunk for chunk in reversed(chunks) if chunk.get("usage"))
                        else:
                            data = json.loads(raw)
                            finish_reason, finish_state, terminal_choices = response_finish([data])
                        usage = data.get("usage")
                        actual = data.get("model")
                        if not isinstance(usage, dict):
                            raise ValueError("missing usage")
                        p, c, total = (usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens"))
                        if (type(p) is not int or type(c) is not int or type(total) is not int
                                or p < 0 or c < 0 or total < 0 or total != p + c or total == 0):
                            raise ValueError("invalid usage totals")
                        if "prompt_cache_hit_tokens" in usage or "prompt_cache_miss_tokens" in usage:
                            hit, miss = (usage.get(k) for k in ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens"))
                            if (type(hit) is not int or type(miss) is not int
                                    or hit < 0 or miss < 0 or hit + miss != p):
                                raise ValueError("invalid cache usage")
                        details = usage.get("completion_tokens_details") or {}
                        if any(type(v) is not int or v < 0 or v > c for v in details.values()):
                            raise ValueError("unaccounted completion usage")
                        known = {"prompt_tokens", "completion_tokens", "total_tokens", "prompt_cache_hit_tokens", "prompt_cache_miss_tokens", "completion_tokens_details", "prompt_tokens_details"}
                        if set(usage) - known:
                            raise ValueError("unknown usage billing category")
                        cost = int(((Decimal(p) * Decimal(str(policy["input_cny_per_mtok"])) +
                                     Decimal(c) * Decimal(str(policy["output_cny_per_mtok"]))) * 1000).to_integral_value(rounding=ROUND_CEILING))
                        if actual != policy["expected_actual_model"]:
                            cost = None  # The approved rate does not price an unknown model.
                            error = "actual model mismatch"
                        elif status != 200:
                            error = "Provider HTTP error"
                        elif self._terminal_failure(finish_state):
                            # Usage remains payable even when terminal evidence
                            # is malformed. Persist both, then stop before client
                            # parsing/retry can admit another physical request.
                            error = self._terminal_failure(finish_state)
                    except (ValueError, TypeError, AttributeError, StopIteration, KeyError, httpx.HTTPError):
                        error = "unreliable or missing Provider usage/response"
                db.execute("INSERT INTO settlements(reservation_id,usage,cost_nano_cny,actual_model,http_status,response_sha256,error) VALUES(?,?,?,?,?,?,?)",
                           (reservation, json.dumps(usage), cost, actual, status, digest, error))
                db.execute("INSERT INTO response_evidence VALUES(?,?,?,?)",
                           (reservation, finish_reason, finish_state, json.dumps(terminal_choices)))
                db.execute("UPDATE fee_monitor SET total_nano_cny=total_nano_cny+?, inflight=NULL, halted=? WHERE singleton=1", (cost or 0, error))
        except (sqlite3.Error, OSError) as exc:
            # The durable in-flight reservation still prevents further sends.
            raise BudgetDenied("fee settlement unavailable; stop") from exc
        if error:
            raise BudgetDenied("fee monitor stopped: " + error)


def response_finish(chunks: list, *, stream: bool = False) -> tuple[str | None, str, list]:
    """Provider truth only; an HTTP 200 or valid JSON never implies stop.

    Keep raw terminal fields for auditing, independently of usage settlement.
    New ledgers own this table; historical ledgers are never migrated/backfilled.
    """
    terminal = []
    invalid = False
    for chunk in chunks:
        if not isinstance(chunk, dict) or not isinstance(chunk.get("choices"), list):
            invalid = True
            continue
        for choice in chunk["choices"]:
            if not isinstance(choice, dict):
                invalid = True
                continue
            index = choice.get("index", 0)
            reason = choice.get("finish_reason")
            if stream and reason is None:
                continue
            terminal.append({"index": index, "finish_reason": reason})
            if type(index) is not int or index != 0 or (reason is not None and (not isinstance(reason, str) or not reason)):
                invalid = True
    reasons = [c["finish_reason"] for c in terminal if isinstance(c["finish_reason"], str)]
    if invalid or len(terminal) > 1:
        return None, "INVALID", terminal
    if not reasons:
        return None, "UNKNOWN", terminal
    reason = reasons[0]
    state = "COMPLETE" if reason == "stop" else "TRUNCATED" if reason == "length" else "OTHER"
    return reason, state, terminal


class BudgetTransport(httpx.BaseTransport):
    def __init__(self, budget: RequestBudget):
        self.budget = budget
        # No SDK is used. Internal retries MUST remain disabled: a transport
        # invocation is one send attempt, including failed connects. Application
        # retries/continuations create a new invocation and reserve again.
        self._transport = httpx.HTTPTransport(retries=0, http2=False, trust_env=False)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        reservation = self.budget.reserve(request)
        from app.core.config import get_settings

        # In retest mode only ADMITTED requests enter wire capture. Denials
        # belong in the budget ledger, never in a table described as sent wire.
        if get_settings().wire_audit_enabled:
            payload = json.loads(request.content)
            record_wire(payload, stream=bool(payload.get("stream", False)))
        try:
            response = self._transport.handle_request(request)
        except Exception:
            if reservation is not None:
                self.budget.settle(reservation, None, "transport exception; usage unknown")
            raise
        if reservation is not None:
            try:
                self.budget.settle(reservation, response)
            except Exception:
                response.close()
                raise
        return response

    def close(self) -> None:
        self._transport.close()


def provider_http_client(timeout: float) -> httpx.Client:
    from app.core.config import get_settings

    settings = get_settings()
    if not settings.llm_retest_mode:
        return httpx.Client(timeout=timeout)
    if settings.llm_retest_profile == "s2":
        budget = RequestBudget(settings.llm_retest_ledger, settings.llm_retest_authorization,
                               settings.llm_retest_request_limit)
    elif settings.llm_retest_profile == "b2-run05/v1":
        from app.ai.run05_budget import Run05Budget

        budget = Run05Budget(settings.llm_retest_ledger, settings.llm_retest_authorization,
                             settings.llm_retest_request_limit)
    else:
        raise BudgetDenied("unknown retest execution profile")
    return httpx.Client(timeout=timeout, transport=BudgetTransport(budget),
                        trust_env=False, follow_redirects=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize a retest ledger OFFLINE; makes no Provider call")
    parser.add_argument("--ledger", required=True)
    parser.add_argument("--authorization", required=True)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    initialize_ledger(args.ledger, args.authorization, args.limit)


if __name__ == "__main__":
    main()
