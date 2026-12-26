"""Проверка доступности источников перед краулингом (правило 4)."""
from availability.checker import SourceStatus, check_sources

__all__ = ["SourceStatus", "check_sources"]
