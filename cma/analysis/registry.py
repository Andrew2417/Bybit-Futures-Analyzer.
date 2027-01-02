"""Реестр AI-модулей: включение/отключение, параметры, перераспределение весов.

Отключение модуля не ломает остальные (раздел 6 ТЗ): Ensemble нормирует веса
по активным. Если активных модулей меньше min_active_modules — надёжный
прогноз невозможен и сигналы блокируются (проверка в EnsembleEngine).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .base import AnalysisContext, BaseModule, ModuleResult
from .futures_ai import FuturesMarketModule
from .order_flow import OrderFlowModule
from .price_action import PriceActionModule
from .regime import MarketRegimeModule
from .technical import TechnicalAnalysisModule
from .volatility_ai import VolatilityModule
from .volume_ai import VolumeAnalysisModule

# Predictive AI регистрируется отдельно (нужны обученные модели):
# см. cma/ml/predictive.py — он реализует тот же BaseModule.


def default_modules() -> list[BaseModule]:
    return [
        TechnicalAnalysisModule(),
        PriceActionModule(),
        VolumeAnalysisModule(),
        OrderFlowModule(),
        FuturesMarketModule(),
        VolatilityModule(),
        MarketRegimeModule(),
    ]


@dataclass
class ModuleInfo:
    name: str
    title: str
    description: str
    params: dict
    enabled: bool
    weight: float


class ModuleRegistry:
    """Хранит экземпляры модулей, их параметры и состояние вкл/выкл."""

    def __init__(self, modules: list[BaseModule] | None = None,
                 enabled: set[str] | None = None,
                 params: dict[str, dict] | None = None) -> None:
        self.modules: dict[str, BaseModule] = {}
        for m in (modules if modules is not None else default_modules()):
            self.modules[m.name] = m
        if params:
            for name, p in params.items():
                if name in self.modules:
                    self.modules[name].params.update(p)
        self.enabled: set[str] = enabled or set(self.modules.keys())
        # regime — служебный модуль: всегда считается включённым
        self.enabled.add("regime")

    def get(self, name: str) -> BaseModule | None:
        return self.modules.get(name)

    def set_enabled(self, name: str, enabled: bool) -> None:
        if name not in self.modules:
            raise KeyError(f"Неизвестный модуль: {name}")
        if enabled:
            self.enabled.add(name)
        else:
            self.enabled.discard(name)
        self.enabled.add("regime")  # режим всегда доступен контекстно

    def set_params(self, name: str, params: dict) -> None:
        if name not in self.modules:
            raise KeyError(f"Неизвестный модуль: {name}")
        self.modules[name].params.update(params)

    def is_enabled(self, name: str) -> bool:
        return name in self.enabled

    def list_modules(self) -> list[ModuleInfo]:
        return [
            ModuleInfo(m.name, m.title, m.description, dict(m.params), name in self.enabled, 0.0)
            for name, m in self.modules.items()
        ]

    def run(self, ctx: AnalysisContext) -> dict[str, ModuleResult]:
        """Выполнить все включённые модули. Исключения модулей не рушат цикл."""
        results: dict[str, ModuleResult] = {}
        for name, m in self.modules.items():
            if name not in self.enabled:
                continue
            try:
                results[name] = m.analyze(ctx)
            except Exception as e:  # noqa: BLE001
                results[name] = ModuleResult(name, 0.0, 0.0, f"Ошибка модуля: {e}", ready=False)
        return results
