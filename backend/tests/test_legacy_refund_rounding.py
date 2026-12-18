"""Every split of saved legacy invoice totals must conserve paise."""
from types import SimpleNamespace

import pytest

from app.core.sale_tax import legacy_line_amounts, prorate


@pytest.mark.parametrize("amounts,discount,tax", [
    ([0.03], 0.01, 0.0),
    ([0.01, 0.01, 0.01], 0.01, 0.01),
    ([1.01, 2.03, 3.07], 0.17, 1.07),
    ([0.01, 0.01], 0.02, 0.0),
])
def test_legacy_allocation_preserves_saved_tax_and_discount(amounts, discount, tax):
    items = [SimpleNamespace(id=index, total_price=value) for index, value in enumerate(amounts)]
    allocated = legacy_line_amounts(items, discount, tax)
    assert round(sum(value[0] for value in allocated.values()), 2) == round(sum(amounts) - discount, 2)
    assert round(sum(value[1] for value in allocated.values()), 2) == tax
    for taxable, gst in allocated.values():
        assert round(sum(prorate(taxable, 1, 3, prior) for prior in range(3)), 2) == taxable
        assert round(sum(prorate(gst, 1, 3, prior) for prior in range(3)), 2) == gst
