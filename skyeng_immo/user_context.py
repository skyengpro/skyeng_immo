"""Run a block as another user, then put the caller's request state back exactly as it was.

Copied from `local_payments.user_context`: Sky-immo must work on a site without local_payments, so it
cannot import it. `frappe.set_user()` also replaces the session, the form data, the permission caches
and the Jinja environments; calling it again to go back leaves the caller with an empty `form_dict`.

Only for ERPNext functions that check doctype permissions with no way to skip them, and only after the
caller's own scope check: Administrator passes every check (frappe/permissions.py, has_permission).
"""

from contextlib import contextmanager

import frappe

# What frappe.set_user() replaces on frappe.local, apart from the cache.
USER_STATE = (
	"session",
	"form_dict",
	"role_permissions",
	"new_doc_templates",
	"user_perms",
	"jenv_restricted",
	"jenv_unrestricted",
)


@contextmanager
def as_user(user: str):
	"""Run the block as `user`, then put the caller's user and request state back as they were."""
	saved = {name: getattr(frappe.local, name, None) for name in USER_STATE}
	# set_user() writes into the session object, so give it a copy and keep the original untouched.
	frappe.local.session = frappe._dict(frappe.local.session)
	try:
		# nosemgrep: frappe-setuser -- scoped to this block, caller's state restored in finally
		frappe.set_user(user)
		yield
	finally:
		for name, value in saved.items():
			setattr(frappe.local, name, value)
		# Start empty: the caller's cache may be stale, and this user's must not outlive the block.
		frappe.local.cache = {}


@contextmanager
def as_administrator():
	"""`as_user("Administrator")`, also restoring the account flag ERPNext sets and never resets."""
	ignore_account_permission = frappe.flags.ignore_account_permission
	try:
		with as_user("Administrator"):
			yield
	finally:
		frappe.flags.ignore_account_permission = ignore_account_permission
