"""Renewal policy constants shared by the account lifecycle and by panel operations.

``vpn_accounts.renewal`` decides what a renewal is; ``panelops.settings_drift`` must know how long a renewal is still
accepted so a panel is never allowed to auto-delete an account earlier. Keeping the number here lets panel operations
read it without importing the account-lifecycle module (see the ``panelops`` import contract in ``pyproject.toml``).
"""

# Default only; the live value is admin-editable via SystemSetting ``renewal.grace_days``.
# An account can be renewed until this many days after its expiry date; after that a new account must be bought.
GRACE_DAYS = 30
MIN_GRACE_DAYS = 0  # 0 switches the window off: an account is renewable only until its expiry
MAX_GRACE_DAYS = 3650


def is_valid_grace_days(value: object) -> bool:
    """The one validation of ``renewal.grace_days``, for the admin write and for every read."""
    return isinstance(value, int) and not isinstance(value, bool) and MIN_GRACE_DAYS <= value <= MAX_GRACE_DAYS
