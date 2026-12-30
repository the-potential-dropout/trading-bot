"""Checks for taxes.py against the published combined table and hand-worked trades."""
import taxes as t

near = lambda a, b, tol=0.005: abs(a - b) <= tol

# Published 2026 combined Quebec rates on the next dollar: (income, other income, capital gains)
for income, ordinary, capital in ((40_000, .2569, .1285), (56_000, .3069, .1535), (80_000, .3612, .1806), (110_000, .4112, .2056),
                                  (120_000, .4571, .2286), (150_000, .4746, .2373), (200_000, .5021, .2510), (300_000, .5331, .2665)):
    assert near(t.tax_on_gain(100, "business", income) / 100, ordinary, 1.1e-4), income
    assert near(t.tax_on_gain(100, "capital", income) / 100, capital, 1.1e-4), income
assert near(t.TOP_RATE, .5331, 1e-4)
assert t.income_tax(16_000) == 0 and near(t.income_tax(18_000), (18_000 - 16_452) * .14 * .835)
# A gain that spans a bracket is split across it.
assert near(t.tax_on_gain(10_000, "business", 50_000), 4_345 * .2569 + 4_178 * .3069 + 1_477 * .361175, 0.5)

# Losses: business ones reduce tax on other income; capital ones do not.
assert near(t.tax_on_gain(-100, "business", 80_000), -36.12, 0.01)
assert t.tax_on_gain(-100, "capital", 80_000) == 0 and t.tax_on_gain(-100, "business", None) == 0

b = t.new_ledgers()
for led in b.values():
    led.buy("X", 10, 1001)            # 10 at 100 plus a 1 fee
    led.buy("X", 10, 1201)            # average cost 110.10
    led.sell("X", 5, 649)             # 5 at 130 less a 1 fee
    assert near(led.gain, 649 - 550.5)

s, full = t.Ledger(True), t.Ledger(False)
for led in (s, full):
    led.buy("X", 10, 1000)
    led.sell("X", 10, 900)            # loss of 100
    led.buy("X", 4, 360)              # 4 of the 10 shares bought back
assert near(full.gain, -100) and near(s.gain, -60) and near(s.cost["X"], 400) and s.open_loss["X"][0] == 6
s.buy("X", 20, 1800)                  # the rest bought back: whole loss now sits in the cost of the shares
assert near(s.gain, 0) and near(s.cost["X"], 2260) and not s.open_loss
assert near(s.if_sold({"X": 2400}), 140) and near(s.gain, 0)      # and the preview changes nothing

p = t.Ledger(True)
p.buy("X", 10, 1000)
p.sell("X", 4, 300)                   # loss of 100 with 6 left: fully denied, shares still held
assert near(p.gain, 0) and near(p.cost["X"], 700)

r = t.summary(b, {"X": 15 * 130}, 200, {"treatment": "business", "other_income_cad": None})
assert r["worst_case"] and near(r["business"]["tax_if_sold"], (98.5 + 1950 - 1651.5) * t.TOP_RATE, 0.01)
print("tax checks passed")
