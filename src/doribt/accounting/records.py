"""仅供已验证数值输出使用的不可变记录工厂，公开构造器保持原样。"""

from collections.abc import Callable
from dataclasses import MISSING, fields
from functools import cache
from typing import Any, cast

from doribt.accounting.orders import Fill, IntentRecord, Order
from doribt.accounting.taxes import TaxLotRecord

_INITIALIZERS = {kind: kind.__init__ for kind in (Order, Fill, IntentRecord, TaxLotRecord)}


def _plain_record(kind: type[object]) -> bool:
    if kind not in (Order, Fill, IntentRecord, TaxLotRecord):
        return False
    if hasattr(kind, "__post_init__") or hasattr(kind, "__slots__"):
        return False
    if kind.__new__ is not object.__new__:
        return False
    if kind.__init__ is not _INITIALIZERS.get(kind):
        return False
    initializer = getattr(kind.__init__, "__code__", None)
    if initializer is None or initializer.co_filename != "<string>":
        return False
    return all(field.init and field.default_factory is MISSING for field in fields(cast(Any, kind)))


@cache
def record_factory[T](kind: type[T]) -> Callable[[tuple[object, ...]], T]:
    constructor = cast(Callable[..., T], kind)
    if not _plain_record(kind):
        return lambda values: constructor(*values)
    names = tuple(field.name for field in fields(cast(Any, kind)))
    size = len(names)
    initializer, allocator = kind.__init__, kind.__new__

    def create(values: tuple[object, ...]) -> T:
        if len(values) != size or kind.__init__ is not initializer or kind.__new__ is not allocator:
            return constructor(*values)
        # 成交与意图各有 12 个字段。按构造器顺序直接写入共享键字典，
        # 大批量记录不再为每个字段创建键值对。其他布局走通用分支。
        result = object.__new__(kind)
        row = result.__dict__
        if size == 12:
            (
                row[names[0]],
                row[names[1]],
                row[names[2]],
                row[names[3]],
                row[names[4]],
                row[names[5]],
                row[names[6]],
                row[names[7]],
                row[names[8]],
                row[names[9]],
                row[names[10]],
                row[names[11]],
            ) = values
        else:
            row.update(zip(names, values, strict=True))
        return result

    return create
