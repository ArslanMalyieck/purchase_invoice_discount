import unittest
from decimal import Decimal

from purchase_invoice_discount.purchase_invoice.calculations import compute_discount


class DiscountCalculationTests(unittest.TestCase):
	def test_fixed_amount(self):
		discount, signed, final = compute_discount(11500, "Amount", amount=1000)
		self.assertEqual(float(discount), 1000)
		self.assertEqual(float(signed), 1000)
		self.assertEqual(float(final), 10500)

	def test_percentage_uses_post_tax_total(self):
		discount, signed, final = compute_discount(11500, "Percentage", percentage=10)
		self.assertEqual(float(discount), 1150)
		self.assertEqual(float(signed), 1150)
		self.assertEqual(float(final), 10350)

	def test_return_uses_negative_signed_row(self):
		discount, signed, final = compute_discount(-11500, "Amount", amount=1000)
		self.assertEqual(float(discount), 1000)
		self.assertEqual(float(signed), -1000)
		self.assertEqual(float(final), -10500)

	def test_negative_and_excess_discounts_are_rejected(self):
		with self.assertRaises(ValueError):
			compute_discount(11500, "Amount", amount=-1)
		with self.assertRaises(ValueError):
			compute_discount(11500, "Amount", amount=11501)
		with self.assertRaises(ValueError):
			compute_discount(11500, "Percentage", percentage=101)
		with self.assertRaises(ValueError):
			compute_discount(0, "Amount", amount=1)

	def test_rounding_to_currency_precision(self):
		discount, signed, final = compute_discount(11500.55, "Percentage", percentage=10, precision=2)
		self.assertEqual(float(discount), 1150.06)
		self.assertEqual(float(final), 10350.49)

	def test_zero_precision_and_three_decimal_precision(self):
		discount, signed, final = compute_discount(1001, "Percentage", percentage=10, precision=0)
		self.assertEqual((discount, signed, final), (Decimal("100"), Decimal("100"), Decimal("901")))
		discount, signed, final = compute_discount(100.005, "Amount", amount=0.005, precision=3)
		self.assertEqual((discount, signed, final), (Decimal("0.005"), Decimal("0.005"), Decimal("100.000")))

	def test_full_discount_and_zero_values(self):
		discount, signed, final = compute_discount(11500, "Percentage", percentage=100)
		self.assertEqual((discount, signed, final), (Decimal("11500"), Decimal("11500"), Decimal("0")))
		discount, signed, final = compute_discount(0, "Amount", amount=0)
		self.assertEqual((discount, signed, final), (Decimal("0"), Decimal("0"), Decimal("0")))
		discount, signed, final = compute_discount(-11500, "Percentage", percentage=100)
		self.assertEqual((discount, signed, final), (Decimal("11500"), Decimal("-11500"), Decimal("0")))

	def test_invalid_inputs_and_types_are_rejected(self):
		for value in ("NaN", "Infinity", "-Infinity", "abc"):
			with self.assertRaises(ValueError):
				compute_discount(11500, "Amount", amount=value)
		with self.assertRaises(ValueError):
			compute_discount(11500, "Percentage", percentage="NaN")
		with self.assertRaises(ValueError):
			compute_discount(11500, "Unsupported", amount=1)
		with self.assertRaises(ValueError):
			compute_discount(11500, "Amount", amount=1000, precision=-1)
