"""Trading Execution Engine — оркестратор торговых режимов (раздел 3 ТЗ).

Режимы изолированы:
- OFF        — анализ работает, исполнение отключено;
- LIVE_TESTING — виртуальные сделки PaperExecutor (комиссии/проскальзывание/funding);
- DEMO       — реальные ордера на демо-аккаунте Bybit (api-demo.bybit.com);
- REAL       — реальная торговля основным аккаунтом.

Ключевые правила:
- каждый подтверждённый сигнал проходит Risk Engine ДО исполнения;
- исполнение и анализ независимы: «Остановить торговлю» не выключает анализ;
- позиции мониторятся: SL→безубыток, трейлинг, контроль ликвидационного запаса;
- закрытие сделки обновляет аккаунт-стейт и может активировать kill-switch.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from ..config import AppConfig
from ..events import Event, bus
from ..logging_setup import get_logger
from ..risk.engine import AccountState, OpenPositionRef, RiskDecision, RiskEngine, TradeProposal
from ..signals.models import Signal
from .bybit_exec import BybitExecutor
from .paper import PaperExecutor, PaperTradeResult

log = get_logger("trading.manager")


class TradingManager:
    def __init__(self, cfg: AppConfig, risk: RiskEngine,
                 paper: PaperExecutor | None = None,
                 bybit_exec: BybitExecutor | None = None,
                 persist_trade: Callable[[dict], Any] | None = None,
                 close_trade: Callable[[str, dict], Any] | None = None) -> None:
        self.cfg = cfg
        self.risk = risk
        self.paper = paper or PaperExecutor(
            fee_taker_bps=cfg.trading.fee_taker_bps,
            slippage_bps=cfg.trading.entry_slippage_bps,
        )
        self.bybit_exec = bybit_exec
        self.persist_trade = persist_trade
        self.close_trade_cb = close_trade
        self.state = AccountState(equity=self._initial_equity(),
                                  available_margin=self._initial_equity(),
                                  peak_equity=self._initial_equity(),
                                  day_key="")
        self.signal_by_symbol: dict[str, str] = {}  # symbol → signal_id
        self._entry_sl_dist: dict[str, float] = {}  # symbol → риск-дистанция (1R)
        self._last_prices: dict[str, float] = {}
        self._instrument_cache: list[dict] = []
        self._trade_meta: dict[str, dict] = {}   # trade_id → {tf, quality, side}

    def _initial_equity(self) -> float:
        # Виртуальный капитал для LIVE_TESTING; для DEMO/REAL берётся с биржи
        return 10_000.0

    # ---------------- режимы ----------------

    @property
    def mode(self) -> str:
        return self.cfg.trading.mode

    def set_mode(self, mode: str) -> None:
        if mode not in {"OFF", "LIVE_TESTING", "DEMO", "REAL"}:
            raise ValueError("Недопустимый режим")
        if mode in {"DEMO", "REAL"} and self.bybit_exec is None:
            raise ValueError("Для DEMO/REAL требуется подключение API Bybit с ключами")
        if mode == "REAL" and self.cfg.bybit.network != "mainnet":
            raise ValueError("Реальная торговля возможна только в сети mainnet")
        self.cfg.trading.mode = mode
        bus.publish_nowait(Event("engine.status", {"trading_mode": mode}))
        log.info("Торговый режим переключён: %s", mode)

    def stop_trading(self) -> None:
        """Мгновенная остановка торговли без остановки анализа (ТЗ 3.4)."""
        self.cfg.trading.mode = "OFF"
        bus.publish_nowait(Event("engine.status", {"trading_mode": "OFF"}))

    def resume_trading(self) -> None:
        self.cfg.trading.mode = "LIVE_TESTING" if self.bybit_exec is None else "DEMO"
        bus.publish_nowait(Event("engine.status", {"trading_mode": self.cfg.trading.mode}))

    @property
    def execution_enabled(self) -> bool:
        return self.cfg.trading.mode != "OFF" and self.cfg.trading.auto_trade_enabled

    # ---------------- исполнение сигналов ----------------

    async def execute_signal(self, signal: Signal, equity: float | None = None) -> RiskDecision:
        """Полный путь исполнения подтверждённого сигнала через Risk Engine."""
        if not self.execution_enabled:
            return RiskDecision(False, ["Автотрейдинг выключен"])
        if self.mode in {"DEMO", "REAL"} and self.cfg.data.offline_demo:
            return RiskDecision(False, ["offline_demo несовместим с биржевой торговлей"])

        eq, available = await self._account(equity)
        self.risk.new_day(self.state)
        self.state.equity = eq
        self.state.available_margin = available
        self.state.open_positions = await self._open_positions()

        proposal = TradeProposal(signal.symbol, signal.side, signal.entry,
                                 signal.stop_loss, signal.take_profit, signal.tf,
                                 signal.quality)
        lot_step, min_qty = await self._lot_filters(signal.symbol)
        decision = self.risk.evaluate(proposal, self.state, lot_step, min_qty)
        signal.risk_verdict = ("Одобрено: qty=%.6f, notional=%.2f USDT, leverage=x%d, риск=%.2f USDT"
                               % (decision.qty, decision.notional, decision.leverage, decision.risk_amount)
                               if decision.approved else "Отклонено Risk Engine: " + "; ".join(decision.reasons))
        if not decision.approved:
            bus.publish_nowait(Event("risk.event", {"kind": "TRADE_REJECTED",
                                                    "symbol": signal.symbol,
                                                    "reasons": decision.reasons}))
            return decision

        try:
            if self.mode == "LIVE_TESTING":
                price = signal.price
                pos = self.paper.open(signal.symbol, signal.side, decision.qty, price,
                                      signal.stop_loss, signal.take_profit,
                                      decision.leverage, signal.id)
                self._entry_sl_dist[signal.symbol] = abs(price - signal.stop_loss)
                self._persist_open(pos.id, signal, decision)
                signal.trade_id = pos.id
                self._trade_meta[pos.id] = {"tf": signal.tf, "quality": signal.quality,
                                            "side": signal.side}
            elif self.mode in {"DEMO", "REAL"}:
                resp = await self.bybit_exec.open(signal.symbol, signal.side, decision.qty,
                                                  signal.entry, signal.stop_loss,
                                                  signal.take_profit, decision)
                signal.trade_id = str(resp.get("orderId", ""))
                self._entry_sl_dist[signal.symbol] = abs(signal.entry - signal.stop_loss)
                trade_id = str(resp.get("orderId", ""))
                self._persist_open(trade_id, signal, decision)
                self._trade_meta[trade_id] = {"tf": signal.tf, "quality": signal.quality,
                                              "side": signal.side}
        except Exception as e:  # noqa: BLE001
            log.exception("Исполнение %s не удалось: %s", signal.symbol, e)
            decision.approved = False
            decision.reasons.append(f"Ошибка исполнения: {e}")
            return decision

        bus.publish_nowait(Event("trade.open", {
            "symbol": signal.symbol, "side": signal.side, "qty": decision.qty,
            "mode": self.mode, "signal_id": signal.id, "trade_id": signal.trade_id,
        }))
        return decision

    # ---------------- мониторинг позиций ----------------

    async def monitor_positions(self, prices: dict[str, float],
                                highs: dict[str, float] | None = None,
                                lows: dict[str, float] | None = None,
                                funding_rates: dict[str, float] | None = None) -> list[dict]:
        """Обработка цен: закрытия по SL/TP (paper), перенос SL в безубыток,
        трейлинг. Вызывается циклом сервера по каждому обновлению цен."""
        cfg_r = self.cfg.risk
        closed: list[dict] = []

        # --- Paper ---
        if self.mode == "LIVE_TESTING":
            for symbol in list(self.paper.positions.keys()):
                price = prices.get(symbol)
                if price is None:
                    continue
                res = self.paper.on_price(symbol, price,
                                          highs.get(symbol), lows.get(symbol),
                                          (funding_rates or {}).get(symbol))
                if res is not None:
                    closed.append(await self._on_paper_closed(res))
                else:
                    await self._maybe_be_or_trail_paper(symbol, price)

        # --- Bybit DEMO/REAL ---
        elif self.mode in {"DEMO", "REAL"} and self.bybit_exec:
            for p in await self.bybit_exec.get_positions():
                symbol = p.get("symbol")
                size = float(p.get("size", 0))
                if not size:
                    continue
                price = prices.get(symbol)
                if price is None:
                    continue
                side = "LONG" if p.get("side") == "Buy" else "SHORT"
                entry = float(p.get("avgPrice", 0) or 0)
                sl = float(p.get("stopLoss", 0) or 0)
                atr = (highs or {}).get(symbol)  # передаётся отдельно при необходимости
                risk_dist = self._entry_sl_dist.get(symbol) or (abs(entry - sl) if sl else 0)
                if risk_dist > 0 and cfg_r.move_sl_to_be_at_rr > 0 and sl:
                    be_needed = self.risk.breakeven_check(entry, sl, side, price, cfg_r.move_sl_to_be_at_rr)
                    be_price = entry if side == "LONG" else entry
                    if be_needed:
                        # перенос в безубыток с небольшим буфером против комиссий
                        buffer = risk_dist * 0.1
                        be = entry + buffer if side == "LONG" else entry - buffer
                        await self._safe_update_stop(symbol, side, be, float(p.get("takeProfit", 0) or 0) or None)
                if cfg_r.trailing_stop_atr_mult > 0 and risk_dist > 0:
                    best = float(p.get("curRealisedPnl", 0) or 0)  # не используется для трейлинга
                    # трейлинг по лучшей цене — берём из кэша high
                    best_price = (highs or {}).get(symbol) or price
                    atr_val = (funding_rates or {}).get(symbol) or risk_dist / 1.5
                    new_sl = self.risk.trailing_check(entry, side, price, best_price,
                                                      atr_val, cfg_r.trailing_stop_atr_mult)
                    if new_sl and ((side == "LONG" and new_sl > sl) or (side == "SHORT" and new_sl < sl)):
                        await self._safe_update_stop(symbol, side, new_sl)
        return closed

    async def _maybe_be_or_trail_paper(self, symbol: str, price: float) -> None:
        pos = self.paper.positions.get(symbol)
        if pos is None:
            return
        cfg_r = self.cfg.risk
        risk_dist = self._entry_sl_dist.get(symbol) or abs(pos.entry_price - pos.stop_loss)
        if risk_dist <= 0:
            return
        if cfg_r.move_sl_to_be_at_rr > 0 and not pos.sl_moved_to_be:
            if self.risk.breakeven_check(pos.entry_price, pos.entry_price - risk_dist
                                         if pos.side == "LONG" else pos.entry_price + risk_dist,
                                         pos.side, price, cfg_r.move_sl_to_be_at_rr):
                buffer = risk_dist * 0.1
                pos.stop_loss = pos.entry_price + buffer if pos.side == "LONG" else pos.entry_price - buffer
                pos.sl_moved_to_be = True
                bus.publish_nowait(Event("position.update", {"symbol": symbol,
                                                             "event": "SL -> безубыток",
                                                             "new_sl": pos.stop_loss}))
        if cfg_r.trailing_stop_atr_mult > 0:
            atr_val = risk_dist / 1.5  # аппроксимация ATR по риск-дистанции
            new_sl = self.risk.trailing_check(pos.entry_price, pos.side, price, pos.best_price,
                                              atr_val, cfg_r.trailing_stop_atr_mult)
            if new_sl and ((pos.side == "LONG" and new_sl > pos.stop_loss) or
                           (pos.side == "SHORT" and new_sl < pos.stop_loss)):
                pos.stop_loss = new_sl
                bus.publish_nowait(Event("position.update", {"symbol": symbol,
                                                             "event": "trailing stop",
                                                             "new_sl": new_sl}))

    async def _safe_update_stop(self, symbol: str, side: str, sl: float,
                                tp: float | None = None) -> None:
        try:
            await self.bybit_exec.update_stop(symbol, side, sl, tp)
            bus.publish_nowait(Event("position.update", {"symbol": symbol,
                                                         "event": "SL обновлён",
                                                         "new_sl": sl}))
        except Exception as e:  # noqa: BLE001
            log.warning("Не удалось обновить SL %s: %s", symbol, e)

    async def _on_paper_closed(self, res: PaperTradeResult) -> dict:
        self.state.peak_equity = max(self.state.peak_equity, self.state.equity)
        self.risk.register_trade_closed(self.state, res.pnl)
        meta = self._trade_meta.pop(res.position.id, {})
        bus.publish_nowait(Event("trade.close", {
            "symbol": res.position.symbol, "side": res.position.side,
            "pnl": round(res.pnl, 4), "reason": res.exit_reason,
            "mode": "LIVE_TESTING", "trade_id": res.position.id,
            "tf": meta.get("tf", ""), "quality": meta.get("quality", 0.0),
        }))
        if res.exit_reason == "SL" and res.pnl < 0:
            bus.publish_nowait(Event("risk.event", {"kind": "LOSS", "symbol": res.position.symbol,
                                                    "pnl": round(res.pnl, 4)}))
        return {"symbol": res.position.symbol, "side": res.position.side,
                "tf": meta.get("tf", ""), "quality": meta.get("quality", 0.0),
                "trade_id": res.position.id,
                "pnl": res.pnl, "reason": res.exit_reason}

    async def close_position(self, symbol: str) -> dict | None:
        """Ручное закрытие позиции из UI."""
        if self.mode == "LIVE_TESTING":
            price = self._last_prices.get(symbol)
            res = self.paper.close(symbol, price or (self.paper.positions[symbol].entry_price
                                                     if symbol in self.paper.positions else 0.0), "MANUAL")
            if res:
                await self._on_paper_closed(res)
                return {"symbol": symbol, "pnl": res.pnl}
        elif self.mode in {"DEMO", "REAL"} and self.bybit_exec:
            return await self.bybit_exec.close(symbol)
        return None

    def note_prices(self, prices: dict[str, float]) -> None:
        self._last_prices.update(prices)

    # ---------------- аккаунт ----------------

    async def _account(self, equity: float | None) -> tuple[float, float]:
        if self.mode == "LIVE_TESTING":
            eq = equity if equity is not None else self.state.equity
            return eq, eq
        if self.mode in {"DEMO", "REAL"} and self.bybit_exec:
            eq, avail = await self.bybit_exec.get_equity()
            return (eq, avail) if eq > 0 else (self.state.equity, self.state.available_margin)
        return self.state.equity, self.state.available_margin

    async def _open_positions(self) -> list[OpenPositionRef]:
        if self.mode == "LIVE_TESTING":
            refs = []
            for sym, pos in self.paper.positions.items():
                refs.append(OpenPositionRef(sym, pos.side, pos.qty, pos.entry_price,
                                            pos.qty * pos.entry_price, pos.leverage))
            return refs
        if self.mode in {"DEMO", "REAL"} and self.bybit_exec:
            refs = []
            for p in await self.bybit_exec.get_positions():
                size = float(p.get("size", 0) or 0)
                if size > 0:
                    refs.append(OpenPositionRef(p["symbol"],
                                                "LONG" if p.get("side") == "Buy" else "SHORT",
                                                size, float(p.get("avgPrice", 0) or 0),
                                                float(p.get("positionValue", 0) or 0),
                                                int(float(p.get("leverage", 1) or 1))))
            return refs
        return []

    async def _lot_filters(self, symbol: str) -> tuple[float, float]:
        """Шаг лота и минимальный объём инструмента (из кэша каталога Bybit)."""
        if self.mode in {"DEMO", "REAL"} and self.bybit_exec and not self._instrument_cache:
            try:
                self._instrument_cache = await self.bybit_exec.client.instruments_info(symbol)
            except Exception as e:  # noqa: BLE001
                log.warning("Каталог инструментов недоступен: %s", e)
        for inst in self._instrument_cache:
            if inst.get("symbol") == symbol:
                lf = inst.get("lotSizeFilter", {})
                step = float(lf.get("qtyStep", 0.001) or 0.001)
                mn = float(lf.get("minOrderQty", 0.001) or 0.001)
                return step, mn
        return 0.001, 0.001

    # ---------------- журналы ----------------

    def _persist_open(self, trade_id: str, signal: Signal, decision: RiskDecision) -> None:
        if not self.persist_trade:
            return
        self.persist_trade({
            "id": trade_id or trade_id_of(signal),
            "signal_id": signal.id, "mode": self.mode, "symbol": signal.symbol,
            "side": signal.side, "qty": decision.qty, "entry_price": signal.entry,
            "stop_loss": signal.stop_loss, "take_profit": signal.take_profit,
            "leverage": decision.leverage, "status": "OPEN",
            "opened_at": int(time.time() * 1000), "exit_reason": "",
            "external_order_id": trade_id, "meta": {},
        })

    def summary(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "execution_enabled": self.execution_enabled,
            "equity": self.state.equity,
            "daily_pnl": self.state.daily_pnl,
            "kill_switch": self.state.kill_switch,
            "open_positions": len(self.state.open_positions),
            "cooldown_until": self.state.cooldown_until,
        }


def trade_id_of(signal: Signal) -> str:
    return f"t-{signal.id}"
