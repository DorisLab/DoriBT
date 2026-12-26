"""只保存规范 JSON，按批提交。断点属于同一研究定义和执行环境。"""

import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from doribt.research.summary import AccountSummary
from doribt.research.trials import Grid, SearchTrial, trial
from doribt.serialization import digest, encode

if TYPE_CHECKING:
    from sqlite3 import Connection


def _account(row: dict[str, Any], metrics: Sequence[str]) -> AccountSummary:
    return AccountSummary(
        row["name"],
        date.fromisoformat(row["start"]),
        date.fromisoformat(row["end"]),
        row["trading_days"],
        row["backend"],
        row["data_fingerprint"],
        row["run_fingerprint"],
        {key: row[key] for key in metrics},
        row["order_reasons"],
        row["intent_reasons"],
        row["periods_per_year"],
        row["risk_free_rate"],
        encode(row["parameters"]),
    )


@dataclass(frozen=True, slots=True)
class Journal:
    path: Path
    fingerprint: str
    metrics: tuple[str, ...]

    def _pack(self, number: int, row: dict[str, Any]) -> tuple[int, str, str]:
        payload = encode(row)
        return number, payload, digest((self.fingerprint, number, payload))

    def _unpack(self, record: tuple[int, str, str]) -> dict[str, Any]:
        number, payload, checksum = record
        if digest((self.fingerprint, number, payload)) != checksum:
            raise ValueError("checkpoint row failed integrity check")
        row: dict[str, Any] = json.loads(payload)
        return row

    @contextmanager
    def _open(self, *, create: bool = False) -> Iterator["Connection"]:
        import sqlite3

        if create:
            self.path.open("xb").close()
        elif not self.path.is_file():
            raise FileNotFoundError(self.path)
        uri = self.path.as_uri() + "?mode=rw"
        with closing(sqlite3.connect(uri, uri=True, autocommit=True)) as db:
            db.execute("BEGIN IMMEDIATE")
            if create:
                db.execute("CREATE TABLE study (id TEXT PRIMARY KEY, completed INTEGER)")
                db.execute("INSERT INTO study VALUES (?,0)", (self.fingerprint,))
                db.execute("CREATE TABLE records (n INTEGER PRIMARY KEY, body TEXT, checksum TEXT)")
            if db.execute("SELECT id FROM study").fetchall() != [(self.fingerprint,)]:
                raise ValueError("checkpoint does not match this study")
            yield db
            db.execute("COMMIT")

    def load(self, resume: bool, grid: Grid) -> list[SearchTrial]:
        items = []
        with self._open(create=not resume) as db:
            count = db.execute("SELECT completed FROM study").fetchone()[0]
            rows = db.execute("SELECT n, body, checksum FROM records WHERE n>=0 ORDER BY n")
            for number, record in enumerate(rows):
                if number != record[0] or number >= len(grid.indices):
                    raise ValueError("invalid checkpoint sequence")
                row = self._unpack(record)
                account = _account(row, self.metrics) if row["status"] == "ok" else None
                item = trial(
                    grid,
                    number,
                    row["status"],
                    error=row["error"],
                    account=account,
                    target_sha256=row["target_sha256"],
                )
                if item.to_dict() != row or item.parameters != grid.parameters(item.index):
                    raise ValueError("inconsistent checkpoint trial")
                items.append(item)
            if count != len(items):
                raise ValueError("incomplete checkpoint")
        return items

    def save(self, results: tuple[SearchTrial, ...]) -> None:
        with self._open() as db:
            first = db.execute("SELECT completed FROM study").fetchone()[0]
            if results[0].number != first:
                raise ValueError("checkpoint was updated concurrently")
            db.executemany(
                "INSERT INTO records VALUES (?,?,?)",
                (self._pack(t.number, t.to_dict()) for t in results),
            )
            db.execute("UPDATE study SET completed=?", (first + len(results),))

    def holdout(self, evaluate: Callable[[], AccountSummary]) -> AccountSummary:
        with self._open() as db:
            saved = db.execute("SELECT n, body, checksum FROM records WHERE n=-1").fetchone()
            if saved is not None:
                return _account(self._unpack(saved), self.metrics)
            summary = evaluate()
            db.execute("INSERT INTO records VALUES (?,?,?)", self._pack(-1, summary.to_dict()))
            return summary
