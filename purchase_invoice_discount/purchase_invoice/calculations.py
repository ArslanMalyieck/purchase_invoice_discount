"""Pure discount arithmetic, independent of a Frappe site."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

DISCOUNT_TYPE_AMOUNT = "Amount"
DISCOUNT_TYPE_PERCENTAGE = "Percentage"
DISCOUNT_TYPES = (DISCOUNT_TYPE_AMOUNT, DISCOUNT_TYPE_PERCENTAGE)


def _decimal(value):
	try:
		number = Decimal(str(value if value is not None else 0))
	except (InvalidOperation, ValueError):
		raise ValueError("Discount values must be numeric") from None
	if not number.is_finite():
		raise ValueError("Discount values must be finite")
	return number


def quantize(value, precision=2):
	step = Decimal(1).scaleb(-int(precision))
	return _decimal(value).quantize(step, rounding=ROUND_HALF_UP)


def compute_discount(pre_grand_total, discount_type, amount=None, percentage=None, precision=2):
	"""Return (positive_discount, signed_row_amount, final_grand_total).

	The special discount is a post-tax deduction. For a normal invoice the
	deduction row amount is positive. For a return (negative grand total) the
	row amount is negative so the discount reverses the original deduction.
	"""
	pre_total = quantize(pre_grand_total, precision)
	if discount_type not in DISCOUNT_TYPES:
		raise ValueError("Discount Type must be Amount or Percentage")

	if discount_type == DISCOUNT_TYPE_PERCENTAGE:
		percent = _decimal(percentage)
		if percent < 0:
			raise ValueError("Discount Percentage cannot be negative")
		if percent > 100:
			raise ValueError("Discount Percentage cannot exceed 100")
		discount = quantize(abs(pre_total) * percent / Decimal("100"), precision)
	else:
		discount = quantize(amount, precision)
		if discount < 0:
			raise ValueError("Discount Amount cannot be negative")

	if not pre_total and discount:
		raise ValueError("Special discount cannot be applied to a zero-value invoice")
	if discount > abs(pre_total):
		raise ValueError("Special discount cannot exceed the pre-discount Grand Total")

	signed_amount = discount if pre_total >= 0 else -discount
	final_total = quantize(pre_total - signed_amount, precision)
	return discount, signed_amount, final_total
