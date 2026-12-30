"""Estimated Canadian income tax on trading gains for a Quebec resident. An estimate, not tax advice.

2026 rates, checked 2026-12-29: canada.ca (federal brackets), taxtips.ca/taxrates/qc.htm (Quebec and combined).
Federal tax is reduced by the 16.5% Quebec abatement. The 29.29% federal step includes the phase-out of the larger
personal amount. Not modelled: other credits and deductions, QPP and health contributions, dividends and foreign
withholding tax, instalments, and interest on borrowed money (so tax is slightly overstated above 1x).

Set per profile in config.json:
  "tax": {"treatment": "business" or "capital", "other_income_cad": 60000}
"business" taxes the whole gain, "capital" half of it. Which one applies depends on how you trade; frequent automated
trading points to business. With other_income_cad null, the top rate is assumed, so the estimate is a worst case.
"""
import copy

YEAR = 2026
FEDERAL = ((58_523, .14), (117_045, .205), (181_440, .26), (258_482, .2929), (float("inf"), .33))
QUEBEC = ((54_345, .14), (108_680, .19), (132_245, .24), (float("inf"), .2575))
ABATEMENT = 0.165
FEDERAL_PERSONAL, QUEBEC_PERSONAL = 16_452, 18_952
TAXED_SHARE = {"business": 1.0, "capital": 0.5}


def _progressive(income, brackets, personal):
    tax, low = 0.0, 0.0
    for high, rate in brackets:
        tax += max(0.0, min(income, high) - low) * rate
        low = high
    return max(0.0, tax - personal * brackets[0][1])


def income_tax(income):
    """Federal plus Quebec tax on a year's taxable income, with only the basic personal amounts claimed."""
    income = max(0.0, income)
    return (_progressive(income, FEDERAL, FEDERAL_PERSONAL) * (1 - ABATEMENT)
            + _progressive(income, QUEBEC, QUEBEC_PERSONAL))


TOP_RATE = FEDERAL[-1][1] * (1 - ABATEMENT) + QUEBEC[-1][1]


def tax_on_gain(gain, treatment, other_income=None):
    """Extra tax caused by a gain in CAD. Negative for a business loss, which lowers tax on other income.

    A capital loss gives nothing back here: it can only offset capital gains, this year or in others.
    """
    taxable = gain * TAXED_SHARE[treatment]
    if taxable < 0 and (treatment == "capital" or other_income is None):
        return 0.0
    if other_income is None:
        return taxable * TOP_RATE
    return income_tax(other_income + taxable) - income_tax(other_income)


class Ledger:
    """Average cost and realized gains in CAD, each trade converted at its own exchange rate, as Canadian rules require.

    With superficial=True (capital treatment), a loss is denied to the extent the same shares are still held or bought
    back within 30 days, and is added to the cost of those shares. A paper run is shorter than 30 days, so every
    buy in it counts. Buys before or after the run, or in your other accounts, are not seen.
    """

    def __init__(self, superficial):
        self.superficial, self.qty, self.cost, self.open_loss, self.gain, self.denied = superficial, {}, {}, {}, 0.0, 0.0

    def _deny(self, sym, amount):
        self.gain += amount
        self.denied += amount
        self.cost[sym] = self.cost.get(sym, 0.0) + amount

    def buy(self, sym, qty, cost_with_fees):
        self.qty[sym] = self.qty.get(sym, 0) + qty
        self.cost[sym] = self.cost.get(sym, 0.0) + cost_with_fees
        shares, loss = self.open_loss.pop(sym, (0, 0.0))
        if shares:
            back = min(qty, shares)
            self._deny(sym, loss * back / shares)
            if shares > back:
                self.open_loss[sym] = (shares - back, loss * (shares - back) / shares)

    def sell(self, sym, qty, proceeds_after_fees):
        cost = self.cost[sym] * qty / self.qty[sym]
        self.qty[sym] -= qty
        self.cost[sym] -= cost
        gain = proceeds_after_fees - cost
        self.gain += gain
        if gain < 0 and self.superficial:
            kept = min(qty, self.qty[sym])
            if kept:
                self._deny(sym, -gain * kept / qty)
            if qty > kept:
                shares, loss = self.open_loss.get(sym, (0, 0.0))
                self.open_loss[sym] = (shares + qty - kept, loss - gain * (qty - kept) / qty)

    def if_sold(self, proceeds):
        """Total gain if everything held were sold for {symbol: CAD after fees}."""
        after = copy.deepcopy(self)
        for sym, cad in proceeds.items():
            if after.qty.get(sym):
                after.sell(sym, after.qty[sym], cad)
        return after.gain


def new_ledgers():
    return {"business": Ledger(False), "capital": Ledger(True)}


def summary(ledgers, proceeds, net_if_sold, settings):
    """What the overlay and the report show. All amounts in CAD."""
    other = settings.get("other_income_cad")
    out = {"treatment": settings.get("treatment", "business"), "worst_case": other is None, "year": YEAR}
    for name, ledger in ledgers.items():
        tax = tax_on_gain(ledger.if_sold(proceeds), name, other)
        out[name] = {"tax_on_closed": round(tax_on_gain(ledger.gain, name, other), 2), "tax_if_sold": round(tax, 2),
                     "after_tax_if_sold": round(net_if_sold - tax, 2), "denied_losses": round(ledger.denied, 2)}
    return out
