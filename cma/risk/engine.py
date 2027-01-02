"""Risk Management Engine — независимый модуль управления рисками (раздел 10 ТЗ).

Все торговые операции проходят через этот движок: он рассчитывает размер
позиции от риска на сделку, проверяет лимиты (кол-во позиций, дневной убыток,
общая просадка, плечо, номинал, маржа), даёт разрешение или блокирует сделку.

Движок детерминированный и чистый по отношению к бирже: аккаунт-стейт
подставляется снаружи (виртуальный для LIVE_TESTING, реальный для DEMO/REAL),
что делает его полностью тестируемым и одинаковым для всех режимов.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field


@dataclass
class OpenPositionRef:
    symbol: str
    side: str
    qty: float
    entry_price: float
    notional: float = 0.0
    leverage: int = 1
    pnl: float = 0.0


@dataclass
class AccountState:
    equity: float                       # общий капитал
    available_margin: float             # доступная маржа
    daily_pnl: float = 0.0              # реализованный PnL за сегодня
    peak_equity: float = 0.0
    open_positions: list[OpenPositionRef] = field(default_factory=list)
    trading_paused_until: int = 0       # ms
    kill_switch: bool = False
    cooldown_until: int = 0             # пауза после убытка
    day_key: str = ""                   # YYYY-MM-DD для дневных лимитов


@dataclass
class TradeProposal:
    symbol: str
    side: str                           # LONG | SHORT
    entry: float
    stop_loss: float
    take_profit: float
    tf: str = ""
    quality: float = 0.0


@dataclass
class RiskDecision:
    approved: bool
    reasons: list[str] = field(default_factory=list)
    qty: float = 0.0                    # размер в базовой монете
    notional: float = 0.0
    leverage: int = 1
    risk_amount: float = 0.0            # денежный риск при срабатывании SL
    kill_switch: bool = False
    cooldown_until: int = 0


class RiskEngine:
    def __init__(self, cfg_risk, min_notional_default: float = 5.0) -> None:
        self.cfg = cfg_risk  # RiskConfig
        self.min_notional_default = min_notional_default

    # ---------------- служебное ----------------

    @staticmethod
    def _today_key() -> str:
        return time.strftime("%Y-%m-%d", time.gmtime())

    def new_day(self, state: AccountState) -> bool:
        """Сброс дневных счётчиков. Возвращает True если наступил новый день."""
        key = self._today_key()
        if state.day_key != key:
            state.day_key = key
            state.daily_pnl = 0.0
            return True
        return False

    def register_trade_closed(self, state: AccountState, pnl: float) -> None:
        """Обновить состояние после закрытия сделки (вызывается исполнителем)."""
        self.new_day(state)
        state.daily_pnl += pnl
        state.equity += pnl
        state.peak_equity = max(state.peak_equity or state.equity, state.equity)
        if pnl < 0 and self.cfg.cooldown_after_loss_minutes > 0:
            state.cooldown_until = int(time.time() * 1000) + self.cfg.cooldown_after_loss_minutes * 60_000
        self._check_kill_switch(state)

    def _check_kill_switch(self, state: AccountState) -> bool:
        """Активация kill-switch: дневной убыток или общая просадка."""
        triggered = False
        now = int(time.time() * 1000)
        if self.cfg.daily_loss_limit_pct > 0 and state.equity > 0:
            if state.daily_pnl <= -state.equity * self.cfg.daily_loss_limit_pct / 100.0:
                triggered = True
        if self.cfg.max_drawdown_pct > 0 and (state.peak_equity or 0) > 0:
            dd = (state.peak_equity - state.equity) / state.peak_equity * 100.0
            if dd >= self.cfg.max_drawdown_pct:
                triggered = True
        if triggered:
            state.kill_switch = True
        return triggered

    def reset_kill_switch(self, state: AccountState) -> None:
        state.kill_switch = False

    # ---------------- оценка сделки ----------------

    def evaluate(self, proposal: TradeProposal, state: AccountState,
                 lot_step: float = 0.001, min_qty: float = 0.001) -> RiskDecision:
        reasons: list[str] = []
        now = int(time.time() * 1000)

        # Kill-switch и паузы
        self._check_kill_switch(state)
        if state.kill_switch:
            return RiskDecision(False, [" Kill-switch: достигнут лимит дневного убытка или максимальной просадки — "
                                        "торговля остановлена"], kill_switch=True)
        if state.trading_paused_until > now:
            return RiskDecision(False, [f"Торговля приостановлена до "
                                        f"{time.strftime('%H:%M:%S', time.localtime(state.trading_paused_until / 1000))}"])
        if state.cooldown_until > now:
            return RiskDecision(False, [f"Cooldown после убытка до "
                                        f"{time.strftime('%H:%M:%S', time.localtime(state.cooldown_until / 1000))}"],
                                cooldown_until=state.cooldown_until)

        # Количество позиций
        same_symbol = [p for p in state.open_positions if p.symbol == proposal.symbol]
        if same_symbol:
            return RiskDecision(False, [f"Позиция по {proposal.symbol} уже открыта — защита от дублирования"])
        if len(state.open_positions) >= self.cfg.max_open_positions:
            return RiskDecision(False, [f"Достигнут лимит открытых позиций ({self.cfg.max_open_positions})"])

        # Валидность цен
        entry, sl, tp = proposal.entry, proposal.stop_loss, proposal.take_profit
        if not (entry > 0 and sl > 0 and tp > 0):
            return RiskDecision(False, ["Некорректные цены входа/SL/TP"])
        if proposal.side == "LONG" and not (sl < entry < tp):
            return RiskDecision(False, ["Для LONG требуется SL < вход < TP"])
        if proposal.side == "SHORT" and not (tp < entry < sl):
            return RiskDecision(False, ["Для SHORT требуется TP < вход < SL"])

        risk_per_unit = abs(entry - sl)
        reward_per_unit = abs(tp - entry)
        rr = reward_per_unit / max(risk_per_unit, 1e-12)
        if rr < self.cfg.min_rr:
            return RiskDecision(False, [f"Risk/Reward {rr:.2f} ниже минимального {self.cfg.min_rr:.2f}"])

        # Расчёт размера позиции по риску
        if state.equity <= 0:
            return RiskDecision(False, ["Некорректный капитал (equity <= 0)"])
        risk_amount = state.equity * self.cfg.risk_per_trade_pct / 100.0
        qty_raw = risk_amount / risk_per_unit
        qty = math.floor(qty_raw / lot_step) * lot_step if lot_step > 0 else qty_raw
        if qty < min_qty:
            return RiskDecision(False, [f"Размер позиции {qty_raw:.6f} ниже минимального лота {min_qty} "
                                        f"(риск {self.cfg.risk_per_trade_pct}% при SL-дистанции {risk_per_unit:.6g})"])

        notional = qty * entry
        # Лимит номинала
        max_notional = state.equity * self.cfg.max_notional_pct_equity / 100.0
        leverage = 1
        if notional > state.available_margin:
            leverage = math.ceil(notional / max(state.available_margin, 1e-9))
        if leverage > self.cfg.max_leverage:
            return RiskDecision(False, [f"Требуемое плечо x{leverage} превышает максимум x{self.cfg.max_leverage}"])
        if notional > max_notional:
            return RiskDecision(False, [f"Номинал {notional:.2f} USDT превышает лимит "
                                        f"{self.cfg.max_notional_pct_equity:.0f}% капитала"])

        # Проверка ликвидационного запаса (изолированная маржа): цена ликвидации
        # не должна быть достижимее, чем SL — иначе SL бесполезен
        liq_buffer = abs(entry - sl) * 3.0
        margin_used = notional / max(leverage, 1)
        if margin_used > 0 and liq_buffer < notional / max(leverage, 1) * 0.1:
            reasons.append("Предупреждение: малый запас до ликвидации")

        return RiskDecision(True, reasons or ["Все лимиты соблюдены"], qty=qty,
                            notional=notional, leverage=leverage, risk_amount=risk_amount)

    # ---------------- позиции / мониторинг ----------------

    def breakeven_check(self, entry: float, sl: float, side: str,
                        current_price: float, move_at_rr: float) -> bool:
        """Нужно ли перенести SL в безубыток: цена прошла move_at_rr × риск-дистанцию.

        Риск-дистанция = |entry − sl| (1R). При move_at_rr=1 перенос происходит,
        когда прибыль достигла 1R.
        """
        if move_at_rr <= 0:
            return False
        risk = abs(entry - sl)
        if risk <= 0:
            return False
        if side == "LONG":
            return current_price >= entry + risk * move_at_rr
        return current_price <= entry - risk * move_at_rr

    def trailing_check(self, entry: float, side: str, current_price: float,
                       best_price: float, atr: float, atr_mult: float) -> float | None:
        """Новый уровень трейлинг-стопа (None — нет улучшения).

        best_price — лучший достигнутый курс (max для LONG, min для SHORT).
        """
        if atr_mult <= 0 or atr <= 0:
            return None
        if side == "LONG":
            new_sl = best_price - atr * atr_mult
            return new_sl if new_sl > entry else None
        new_sl = best_price + atr * atr_mult
        return new_sl if new_sl < entry else None
