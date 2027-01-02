"""Тесты ML-слоя: признаки (причинность), разметка, обучение GBDT, калибровка."""

from __future__ import annotations

import numpy as np

from cma.backtest.synthetic import synthetic_ohlcv
from cma.indicators import atr as atr_i
from cma.ml.calibration import BinnedCalibrator
from cma.ml.features import FEATURE_NAMES, build_features
from cma.ml.labeling import forward_returns, triple_barrier_labels, walk_forward_split
from cma.ml.models_gbdt import GBDTClassifier, GBDTRegressor


def _data(n=300, seed=5):
    return synthetic_ohlcv(n=n, tf_ms=15 * 60 * 1000, seed=seed)


def test_features_shape_and_names():
    d = _data()
    X = build_features(d["ts"], d["open"], d["high"], d["low"], d["close"], d["volume"])
    assert X.shape == (300, len(FEATURE_NAMES))
    assert np.isfinite(X[100:]).all()  # после прогрева — без NaN


def test_features_causal():
    """Признаки на баре i не зависят от будущих баров."""
    d = _data()
    X_full = build_features(d["ts"], d["open"], d["high"], d["low"], d["close"], d["volume"])
    cut = 200
    X_cut = build_features(d["ts"][:cut], d["open"][:cut], d["high"][:cut],
                           d["low"][:cut], d["close"][:cut], d["volume"][:cut])
    np.testing.assert_allclose(X_full[:cut], X_cut, equal_nan=True)


def test_triple_barrier_labels():
    d = _data()
    a = atr_i(d["high"], d["low"], d["close"], 14)
    labels = triple_barrier_labels(d["ts"], d["open"], d["high"], d["low"],
                                   d["close"], a, horizon=8, sl_atr_mult=1.0, tp_atr_mult=2.0)
    assert set(labels) == {"label_up", "label_tp", "label_sl"}
    for v in labels.values():
        assert v.shape == (300,)
        assert set(np.unique(v[np.isfinite(v)])).issubset({0.0, 1.0})
    assert np.isnan(labels["label_up"][-9:]).all()  # нет горизонта


def test_forward_returns_and_split():
    d = _data()
    fr = forward_returns(d["close"], horizon=8)
    assert fr.shape == (300,)
    assert np.isnan(fr[-8:]).all()
    tr, va = walk_forward_split(1000, 0.2)
    assert tr == 800 and va == 1000


def test_gbdt_classifier_and_regressor():
    rng = np.random.default_rng(0)
    n = 400
    X = rng.normal(size=(n, len(FEATURE_NAMES)))
    y_cls = (X[:, 0] + X[:, 1] > 0).astype(int)
    y_reg = np.abs(X[:, 0]) * 2.0

    clf = GBDTClassifier("test_cls")
    clf.fit(X[:300], y_cls[:300], X[300:], y_cls[300:])
    p = clf.predict_proba(X[:10])
    assert p.shape == (10,)
    assert ((p >= 0) & (p <= 1)).all()

    reg = GBDTRegressor("test_reg")
    reg.fit(X[:300], y_reg[:300])
    pred = reg.predict(X[:10])
    assert pred.shape == (10,)
    assert (pred >= 0).all()


def test_binned_calibrator():
    rng = np.random.default_rng(1)
    p = rng.random(300)
    y = (rng.random(300) < p).astype(float)
    cal = BinnedCalibrator()
    cal.fit(p, y)
    q = cal.transform(p)
    assert q.shape == p.shape
    assert ((q >= 0) & (q <= 1)).all()
