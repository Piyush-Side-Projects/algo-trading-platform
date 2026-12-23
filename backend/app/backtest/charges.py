"""Zerodha equity delivery charges (NSE), as published on zerodha.com/charges (checked 23 Dec 2026).

- Brokerage: zero. STT: 0.1% on buy and sell. NSE transaction charge: 0.00307%. SEBI: Rs 10 per crore.
- GST: 18% on brokerage + SEBI + transaction charges. Stamp duty: 0.015% on the buy side.
- DP charge: Rs 15.34 (GST included) per stock per day on which it is sold, whatever the quantity.
Income tax on gains is not a trading charge and is not included.
"""
from __future__ import annotations

from pydantic import BaseModel

STT = 0.001
EXCHANGE = 0.0000307
SEBI = 10 / 1e7
GST = 0.18
STAMP = 0.00015
DP_PER_SELL_DAY = 15.34


class Charges(BaseModel):
    brokerage: float = 0.0
    stt: float = 0.0
    exchange: float = 0.0
    sebi: float = 0.0
    gst: float = 0.0
    stamp: float = 0.0
    dp: float = 0.0

    @property
    def total(self) -> float:
        return self.brokerage + self.stt + self.exchange + self.sebi + self.gst + self.stamp + self.dp

    def __add__(self, o: "Charges") -> "Charges":
        return Charges(**{k: getattr(self, k) + getattr(o, k) for k in Charges.model_fields})


def _both(value: float) -> dict:
    ex, sebi = value * EXCHANGE, value * SEBI
    return {"stt": value * STT, "exchange": ex, "sebi": sebi, "gst": (ex + sebi) * GST}


def buy_charges(value: float) -> Charges:
    return Charges(**_both(value), stamp=value * STAMP)


def sell_charges(value: float, first_sale_today: bool = True) -> Charges:
    """first_sale_today: the DP charge is taken once per stock per day, however many sell orders there are."""
    return Charges(**_both(value), dp=DP_PER_SELL_DAY if first_sale_today else 0.0)
