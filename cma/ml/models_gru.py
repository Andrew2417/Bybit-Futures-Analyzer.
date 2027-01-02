"""TinyGRU — компактная GRU-сеть на чистом numpy с ручным BPTT и Adam.

Назначение: локальное выполнение нейросети на устройствах без GPU и без
тяжёлых фреймворков (Android/Termux, дешёвый VPS). Архитектура:

    z_t = σ(Wz·x_t + Uz·h_{t-1} + bz)
    r_t = σ(Wr·x_t + Ur·h_{t-1} + br)
    h̃_t = tanh(Wh·x_t + Uh·(r_t ⊙ h_{t-1}) + bh)
    h_t = (1-z_t)⊙h_{t-1} + z_t⊙h̃_t
    y = σ(Wy·h_T + by)                       # только последний шаг последовательности

Размер сети намеренно маленький (hidden 8–32) — inference на 1000 баров
занимает миллисекунды. Замена на LSTM/Transformer/ONNX не требует менять
интерфейс Predictor (fit/predict_proba/save/load).
"""

from __future__ import annotations

import math

import numpy as np


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -30, 30)))


class TinyGRU:
    def __init__(self, input_dim: int, hidden_dim: int = 16, seq_len: int = 32, seed: int = 42) -> None:
        rng = np.random.default_rng(seed)
        self.input_dim = input_dim
        self.hidden_dim = hidden_dim
        self.seq_len = seq_len

        def init(fan_in: int, fan_out: int) -> np.ndarray:
            lim = math.sqrt(6.0 / (fan_in + fan_out))
            return rng.uniform(-lim, lim, size=(fan_out, fan_in))

        self.Wz, self.Uz, self.bz = init(input_dim, hidden_dim), init(hidden_dim, hidden_dim), np.zeros(hidden_dim)
        self.Wr, self.Ur, self.br = init(input_dim, hidden_dim), init(hidden_dim, hidden_dim), np.zeros(hidden_dim)
        self.Wh, self.Uh, self.bh = init(input_dim, hidden_dim), init(hidden_dim, hidden_dim), np.zeros(hidden_dim)
        self.Wy = rng.uniform(-lim, lim, size=(1, hidden_dim)) if False else init(hidden_dim, 1).ravel()
        self.by = np.zeros(1)

        # Adam state
        self._adam = {k: (np.zeros_like(v), np.zeros_like(v)) for k, v in self._params().items()}
        self._t = 0
        self.trained = False

    # ---------------- параметры ----------------

    def _params(self) -> dict[str, np.ndarray]:
        return {
            "Wz": self.Wz, "Uz": self.Uz, "bz": self.bz,
            "Wr": self.Wr, "Ur": self.Ur, "br": self.br,
            "Wh": self.Wh, "Uh": self.Uh, "bh": self.bh,
            "Wy": self.Wy, "by": self.by,
        }

    # ---------------- forward ----------------

    def _forward(self, X: np.ndarray) -> tuple[float, dict]:
        """X: [B, T, F]. Возвращает (loss_bce, cache)."""
        B, T, _ = X.shape
        H = self.hidden_dim
        hs = np.zeros((T, B, H))
        hs_prev = np.zeros((B, H))
        z_all = np.zeros((T, B, H))
        r_all = np.zeros((T, B, H))
        htilde_all = np.zeros((T, B, H))
        rhh_all = np.zeros((T, B, H))

        for t in range(T):
            x_t = X[:, t, :]  # [B, F]
            zt = _sigmoid(x_t @ self.Wz.T + hs_prev @ self.Uz.T + self.bz)
            rt = _sigmoid(x_t @ self.Wr.T + hs_prev @ self.Ur.T + self.br)
            rhh = rt * hs_prev
            ht_ = np.tanh(x_t @ self.Wh.T + rhh @ self.Uh.T + self.bh)
            h_t = (1 - zt) * hs_prev + zt * ht_
            hs[t] = h_t
            z_all[t], r_all[t], htilde_all[t], rhh_all[t] = zt, rt, ht_, rhh
            hs_prev = h_t

        y_logit = hs[-1] @ self.Wy + self.by
        y = _sigmoid(y_logit.ravel())
        return float(y.sum()), {"hs": hs, "z": z_all, "r": r_all, "ht": htilde_all,
                                "rhh": rhh_all, "y": y}

    def loss_and_grads(self, X: np.ndarray, y_true: np.ndarray) -> tuple[float, dict[str, np.ndarray]]:
        """BCE-лосс и градиенты по всем параметрам (BPTT)."""
        B, T, _ = X.shape
        H = self.hidden_dim
        loss, cache = self._forward(X)
        y = cache["y"]
        eps = 1e-7
        loss = -np.mean(y_true * np.log(np.clip(y, eps, 1)) + (1 - y_true) * np.log(np.clip(1 - y, eps, 1)))

        grads = {k: np.zeros_like(v) for k, v in self._params().items()}
        p = self._params()

        # dL/dy (BCE)
        dy = (y - y_true) / B  # [B]
        hs = cache["hs"]

        dh_t = np.outer(dy, self.Wy)  # [B, H] от выхода
        grads["Wy"] += (dy[:, None] * hs[-1]).sum(axis=0)
        grads["by"] += dy.sum()

        for t in range(T - 1, -1, -1):
            h_prev = hs[t - 1] if t > 0 else np.zeros((B, H))
            zt, rt, ht_ = cache["z"][t], cache["r"][t], cache["ht"][t]
            rhh = cache["rhh"][t]
            x_t = X[:, t, :]

            dz = dh_t * (ht_ - h_prev)
            dz_pre = dz * zt * (1 - zt)
            dht = dh_t * zt * (1 - ht_ ** 2)

            grads["Wz"] += dz_pre.T @ x_t
            grads["Uz"] += dz_pre.T @ h_prev
            grads["bz"] += dz_pre.sum(axis=0)

            grads["Wh"] += dht.T @ x_t
            grads["Uh"] += dht.T @ rhh
            grads["bh"] += dht.sum(axis=0)

            dr = (dht @ self.Uh) * h_prev
            dh_prev = dh_t * (1 - zt) + dz_pre @ self.Uz + dr * rt * (1 - rt) @ self.Ur + (dht @ self.Uh) * rt
            grads["Wr"] += (dr * rt * (1 - rt)).T @ x_t
            grads["Ur"] += (dr * rt * (1 - rt)).T @ h_prev
            grads["br"] += (dr * rt * (1 - rt)).sum(axis=0)

            dh_t = dh_prev

        return float(loss), grads

    # ---------------- обучение ----------------

    def fit(self, X: np.ndarray, y: np.ndarray, X_val: np.ndarray | None = None,
            y_val: np.ndarray | None = None, epochs: int = 6, batch_size: int = 64,
            lr: float = 0.005, verbose: bool = False) -> dict:
        X = np.asarray(X, float)
        y = np.asarray(y, float)
        beta1, beta2, eps = 0.9, 0.999, 1e-8
        history: dict[str, list[float]] = {"loss": [], "val_loss": []}
        best_val = float("inf")
        n = X.shape[0]
        rng = np.random.default_rng(0)

        for epoch in range(epochs):
            idx = rng.permutation(n)
            epoch_loss = 0.0
            for start in range(0, n, batch_size):
                bidx = idx[start: start + batch_size]
                loss, grads = self.loss_and_grads(X[bidx], y[bidx])
                epoch_loss += loss * len(bidx)
                self._t += 1
                for k, g in grads.items():
                    m, v = self._adam[k]
                    m[:] = beta1 * m + (1 - beta1) * g
                    v[:] = beta2 * v + (1 - beta2) * (g * g)
                    mhat = m / (1 - beta1 ** self._t)
                    vhat = v / (1 - beta2 ** self._t)
                    p = self._params()[k]
                    p -= lr * mhat / (np.sqrt(vhat) + eps)
            epoch_loss /= n
            history["loss"].append(epoch_loss)

            if X_val is not None and len(X_val) > 0:
                val_loss, _ = self.loss_and_grads(X_val, y_val)
                history["val_loss"].append(val_loss)
                best_val = min(best_val, val_loss)
            if verbose:
                print(f"epoch {epoch + 1}: loss={epoch_loss:.4f} val={history['val_loss'][-1] if X_val is not None else '—'}")

        self.trained = True
        metrics = {"final_loss": history["loss"][-1]}
        if history["val_loss"]:
            metrics["final_val_loss"] = history["val_loss"][-1]
        return metrics

    # ---------------- инференс ----------------

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        if not self.trained:
            raise RuntimeError("Модель не обучена")
        _, cache = self._forward(np.asarray(X, float))
        return np.clip(cache["y"], 1e-6, 1 - 1e-6)

    # ---------------- персистентность ----------------

    def save(self, path: str) -> None:
        np.savez(path, **self._params(), meta=np.array([self.input_dim, self.hidden_dim, self.seq_len, int(self.trained)]))

    def load(self, path: str) -> "TinyGRU":
        data = np.load(path, allow_pickle=False)
        meta = data["meta"]
        self.input_dim, self.hidden_dim, self.seq_len, trained = int(meta[0]), int(meta[1]), int(meta[2]), bool(meta[3])
        for k in self._params():
            setattr(self, k, data[k])
        self._adam = {k: (np.zeros_like(v), np.zeros_like(v)) for k, v in self._params().items()}
        self.trained = trained
        return self
