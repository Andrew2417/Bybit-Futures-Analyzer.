"""Тесты конфигурации: глубокий merge, пороги, сериализация."""

from __future__ import annotations

from cma.config import (AppConfig, TF_LABELS, TF_MINUTES, config_from_json,
                        config_to_json)


def test_deep_merge_partial_config():
    cfg = config_from_json({"risk": {"risk_per_trade_pct": 2.5},
                            "quality": {"threshold_global": 80.0}})
    assert cfg.risk.risk_per_trade_pct == 2.5
    assert cfg.quality.threshold_global == 80.0
    # остальные поля не сброшены
    assert cfg.risk.max_open_positions == AppConfig().risk.max_open_positions
    assert cfg.trading.symbols == AppConfig().trading.symbols


def test_roundtrip_json():
    cfg = AppConfig()
    cfg.trading.symbols = ["BTCUSDT", "SOLUSDT"]
    cfg.quality.threshold_global = 72.0
    restored = config_from_json(config_to_json(cfg))
    assert restored.trading.symbols == ["BTCUSDT", "SOLUSDT"]
    assert restored.quality.threshold_global == 72.0


def test_all_timeframes_supported():
    expected = {"1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d", "1w"}
    assert expected.issubset(set(TF_MINUTES))
    assert expected.issubset(set(TF_LABELS))


def test_threshold_resolution():
    cfg = AppConfig()
    cfg.quality.threshold_global = 60.0
    cfg.quality.thresholds_by_tf = {"15m": 75.0}
    cfg.quality.thresholds_by_symbol = {"BTCUSDT": 85.0}
    assert cfg.threshold_for("ETHUSDT", "1h", "LONG") == 60.0
    assert cfg.threshold_for("ETHUSDT", "15m", "LONG") == 75.0
    assert cfg.threshold_for("BTCUSDT", "1h", "LONG") == 85.0  # symbol имеет приоритет над tf
