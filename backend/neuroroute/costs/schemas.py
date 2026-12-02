from typing import Annotated, Literal

from pydantic import Field

from neuroroute.core.contracts import Contract, CurrencyCode, FiniteDecimal


class CostMeasurement(Contract):
    amount: Annotated[FiniteDecimal, Field(ge=0)]
    currency: CurrencyCode
    basis: Literal["reported", "estimated"]
