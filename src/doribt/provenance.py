"""Run facts and hashes without collecting environment secrets or copying strategy code."""

import hashlib
import inspect
import json
import os
import platform
from collections.abc import Callable
from dataclasses import asdict, dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, cast

from doribt.accounting.costs import Costs
from doribt.accounting.taxes import TAX_POLICY
from doribt.market.data import MarketData
from doribt.runtime.context import Context
from doribt.runtime.slippage import BarExecution
from doribt.runtime.target_encoding import target_columns
from doribt.runtime.targets import PositionTargets, WeightTargets
from doribt.serialization import digest as digest
from doribt.serialization import encode as encode
from doribt.serialization import parameters_copy as parameters_copy

MODEL = "daily-fixed-shares-next-open-v1"


def bind_strategy(
    strategy: Callable[..., None], parameters: dict[str, Any]
) -> Callable[[Context], None]:
    try:
        inspect.signature(strategy).bind(None, **parameters)
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"strategy must accept context and the supplied parameters: {error}"
        ) from error

    def callback(context: Context) -> None:
        strategy(context, **parameters)

    return callback


def target_json(strategy: PositionTargets | WeightTargets) -> str:
    """完整目标仅编码一次。股数目标同时记录可能影响资金分配的提交顺序。"""
    inputs: dict[str, object]
    if isinstance(strategy, PositionTargets):
        kind = "position_targets"
        inputs = {
            "sessions": strategy.sessions,
            "symbol_order": tuple(strategy.quantities),
        }
        columns = {"quantities": target_columns(strategy.quantities, strategy._values)}
    else:
        kind = "weight_targets"
        inputs = {
            "sessions": strategy.sessions,
            "rebalance": strategy.rebalance,
            "sizing": strategy.sizing,
        }
        columns = {"weights": target_columns(strategy.weights, strategy._values)}
        if strategy.rebalance_on:
            inputs["rebalance_on"] = strategy.rebalance_on
    encoded = encode_run(inputs, columns)
    fragments = {"inputs": encoded}
    if strategy._composition is not None:
        fragments["composition"] = strategy._composition
    return encode_run(
        {"kind": kind, "input_sha256": hashlib.sha256(encoded.encode()).hexdigest()},
        fragments,
    )


def callable_info(strategy: Callable[..., object]) -> dict[str, object]:
    identity = strategy if inspect.isfunction(strategy) else type(strategy)
    try:
        source_hash = hashlib.sha256(inspect.getsource(identity).encode()).hexdigest()
    except (OSError, TypeError):
        source_hash = None
    return {
        "module": identity.__module__,
        "name": identity.__qualname__,
        "source_sha256": source_hash,
        "external_state": "not_captured",
    }


def _versions(backend: str) -> dict[str, str]:
    versions = {"python": platform.python_version(), "platform": platform.platform()}
    packages = ["doribt", "numpy"] + (["numba", "llvmlite"] if backend == "numba" else [])
    for package in packages:
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = "not_installed"
    return versions


@dataclass(frozen=True)
class RunInfo:
    """Immutable canonical JSON; ``to_dict`` returns a fresh editable copy."""

    json: str

    def to_dict(self) -> dict[str, Any]:
        value: dict[str, Any] = json.loads(self.json)
        return value

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.json.encode("utf-8")).hexdigest()


def data_info(data: MarketData) -> dict[str, object]:
    rules, actions = [p.to_dict() for p in data.rules.periods], [a.to_dict() for a in data.actions]
    return {
        "fingerprint": data.fingerprint,
        "source": data.source,
        "instruments": [asdict(i) for i in data.instruments],
        "sessions": list(data.sessions),
        "frequency": data.clock.frequency if data.clock else "1d",
        "timestamps": list(data.timeline) if data.clock else None,
        "rules": rules,
        "rule_provenance": data.rules.provenance(),
        "actions": actions,
        "rules_sha256": digest(rules),
        "actions_sha256": digest(actions),
        "adjustments": [asdict(item) for item in data.adjustments],
    }


def encode_run(payload: dict[str, object], fragments: dict[str, str]) -> str:
    """Join canonical immutable JSON fragments without re-encoding every timestamp.

    Only data/target snapshots are cached; code hashes, parameters and dependency
    versions are still captured for each run. The result remains ordinary canonical
    JSON, byte-identical to encode() on the complete object.
    """
    entries = {key: encode(value) for key, value in payload.items()} | fragments
    return "{" + ", ".join(encode(key) + ": " + entries[key] for key in sorted(entries)) + "}"


def _code_hashes(root: Path) -> dict[str, str]:
    # 每轮重新读取源码，跳过 JIT 和解释器缓存中的二进制文件。
    hashes = {}
    for directory, directories, files in os.walk(root):
        if "__pycache__" in directories:
            directories.remove("__pycache__")
        # 同目录的模块共用相对前缀。仍对每个文件重读原始字节，避免复用过期源码。
        folder = Path(directory)
        parent = folder.relative_to(root).as_posix()
        prefix = "" if parent == "." else parent + "/"
        for name in files:
            if name.endswith((".py", ".c")):
                hashes[prefix + name] = hashlib.sha256((folder / name).read_bytes()).hexdigest()
    return hashes


@dataclass(frozen=True)
class EngineIdentity:
    """一次调用的代码与依赖快照，不在进程全局缓存。"""

    versions: dict[str, str]
    engine_sha256: str


def engine_identity(backend: str) -> EngineIdentity:
    from doribt.runtime.native_records import implementation_identity

    code = _code_hashes(Path(__file__).parent)
    code["@record_materializer"] = implementation_identity()
    return EngineIdentity(_versions(backend), digest(code))


def run_info(
    data: MarketData,
    initial_cash: int,
    costs: Costs,
    strategy: Callable[..., None],
    parameters: dict[str, Any],
    backend: str,
    execution: BarExecution | None = None,
    *,
    data_json: str | None = None,
    metadata: dict[str, object] | None = None,
    identity: EngineIdentity | None = None,
) -> RunInfo:
    identity = identity or engine_identity(backend)
    strategy_json = (
        cast(PositionTargets | WeightTargets, strategy)._provenance_json
        if type(strategy) in (PositionTargets, WeightTargets)
        else encode({"kind": "callback", **callable_info(strategy)})
    )
    payload: dict[str, object] = {
        "schema": "doribt.run/1",
        "model": MODEL if execution is None else "bar-partial-next-open-v2",
        "execution": None
        if execution is None
        else {
            "participation_ppm": int(execution.compile()[0]),
            "slippage": type(execution.slippage).__name__,
            "parameters": asdict(execution.slippage),
            "slippage_policy": execution.slippage_policy,
            "reference_price": "bar_open",
            "quantity_unit": "shares",
            "capacity_basis": "final_bar_volume",
            "fill_known": "bar_end",
            "cash_policy": "reservation_plus_unreserved_cash",
            "spending_limit": "explicit_max_spend_including_fees",
        },
        "backend": backend,
        "execution_path": "scheduled_segments"
        if execution is not None and type(strategy) in (PositionTargets, WeightTargets)
        else "bar_callbacks",
        "initial_cash_units": initial_cash,
        "costs": dict(
            zip(
                ("commission_ppm", "minimum_commission_units", "slippage_ticks"),
                map(int, costs.compile()),
                strict=True,
            )
        ),
        "tax_policy": TAX_POLICY,
        "tax_policy_reviewed_on": "2026-10-12",
        "market_tax_policies": {
            symbol: "bse-individual/2024-8@2026-12-08"
            for symbol, profile in data.rules.profiles
            if profile == "bse_stock"
        },
        "parameters": parameters,
        "versions": identity.versions,
        "engine_sha256": identity.engine_sha256,
        "assumptions": {
            "decision": "close",
            "execution": "next_supplied_open"
            if execution is None
            else "next_bar_open_reference_confirmed_at_bar_end",
            "quantity": "fixed_at_decision" if execution is None else "per_intent_sizing",
            "allocation": "sells_then_symbol_order"
            if execution is None
            else "sells_then_submission_order",
            "prices": "raw",
            "external_cash_flows": False,
            "final_liquidation": False,
            "order_lifetime": "one_open_attempt"
            if execution is None
            else "explicit_next_bar_or_day",
        },
    }
    return RunInfo(
        encode_run(
            payload | (metadata or {}),
            {
                "data": data_json if data_json is not None else encode(data_info(data)),
                "strategy": strategy_json,
            },
        )
    )
