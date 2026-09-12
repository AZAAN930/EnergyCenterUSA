"""SQL Server persistence types for validated JSON stored as nvarchar(max)."""

from typing import Any

from pydantic import TypeAdapter
from sqlalchemy.dialects.mssql import NVARCHAR
from sqlalchemy.engine.interfaces import Dialect
from sqlalchemy.types import TypeDecorator


class PydanticJSONText(TypeDecorator[Any]):
    """Validate structured values with Pydantic and persist them as JSON text."""

    impl = NVARCHAR
    cache_ok = True

    def __init__(self, python_type: Any) -> None:
        super().__init__(length=None)
        self._adapter = TypeAdapter(python_type)

    def process_bind_param(self, value: Any, dialect: Dialect) -> str | None:
        del dialect
        if value is None:
            return None
        validated = self._adapter.validate_python(value)
        return self._adapter.dump_json(validated).decode("utf-8")

    def process_result_value(self, value: str | None, dialect: Dialect) -> Any:
        del dialect
        if value is None:
            return None
        return self._adapter.validate_json(value)
