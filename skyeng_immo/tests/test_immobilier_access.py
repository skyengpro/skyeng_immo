"""The gate and parking methods of the Immobilier module are for staff and guards only.

They are whitelisted for the desk, so any signed-in account can call them by URL: each one must
check the caller's permission before it reads or reveals an occupant, a visitor or a vehicle.
"""

import frappe
from frappe.tests import IntegrationTestCase

from skyeng_immo.immobilier.doctype.parking_space.parking_space import parking_summary
from skyeng_immo.immobilier.doctype.sky_immo_settings.test_sky_immo_settings import make_user
from skyeng_immo.immobilier.doctype.vehicle.vehicle import lookup_plate
from skyeng_immo.immobilier.doctype.visitor_log.visitor_log import check_out_visitor, currently_inside


class TestGateMethodsAreForStaff(IntegrationTestCase):
	def test_landlords_and_tenants_are_refused(self):
		calls = {
			"lookup_plate": lambda: lookup_plate("_TEST-PLATE"),
			"currently_inside": currently_inside,
			"parking_summary": parking_summary,
			# Refused before the visit is read, so its existence and visitor are not revealed.
			"check_out_visitor": lambda: check_out_visitor("_TEST-VISIT"),
		}
		for role in ("Landlord", "Tenant"):
			user = make_user(f"_test_immo_gate_{role.lower()}@example.com", [role])
			for name, call in calls.items():
				with self.subTest(role=role, method=name), self.set_user(user):
					with self.assertRaises(frappe.PermissionError):
						call()

	def test_guards_keep_their_tools(self):
		guard = make_user("_test_immo_gate_guard@example.com", ["Gardien"])
		with self.set_user(guard):
			self.assertFalse(lookup_plate("_TEST-PLATE")["known"])
			self.assertIsInstance(currently_inside(), list)
			self.assertIsInstance(parking_summary(), list)
