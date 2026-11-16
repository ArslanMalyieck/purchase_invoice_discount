import unittest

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
