import datetime as dt
import uuid

from pydantic import BaseModel, Field
from melorin.core.limits import MAX_DAYS, MAX_TRAFFIC_GB


class VpnAccountOut(BaseModel):
    id: uuid.UUID
    username: str
    status: str
    is_test: bool
    expires_at: dt.datetime | None
    traffic_limit_bytes: int
    traffic_used_bytes: int | None  # None = the panel did not answer / not read (Melorin does not store usage)
    subscription_url: str | None
    links: list | None
    destination_id: uuid.UUID | None
    created_at: dt.datetime
    updated_at: dt.datetime
    can_renew: bool = False  # inside the renewal window (up to 10 days after expiry) and not a test/revoked account
    renew_until: dt.datetime | None = None
    renew_note: str | None = None  # Core's own words for "why not renewable" (shown as is by every channel; None when renewable)
    store_id: uuid.UUID | None = None
    days_left: int | None = None  # None = no expiry
    usage_percent: int | None = None  # None = unlimited volume
    health: str = "active"  # active | expiring | expired | depleted | disabled
    can_return: bool = False  # مرجوعی: volume account, <= 3 days old, <= 5% used, not renewed, daily limit not reached
    return_note: str | None = None  # Core's own words for "why not returnable" (None when returnable)
    next_plan_queued: bool = False  # PG-09: a prepaid package is waiting; it starts by itself when the current one ends
    next_plan_queued_at: dt.datetime | None = None
    # PG-02: Core's own words for a state the customer would otherwise not understand (``on_hold``, volume used up), and the one
    # action that fixes it ("renew"); both None when nothing needs saying. Channels show them as they are.
    state_note: str | None = None
    suggested_action: str | None = None
    # mediator rule: ``live`` is False only when live reading is on and the panel could not answer; the numbers above are then empty
    # and ``live_note`` says "temporarily unavailable" (never an old number)
    live: bool = True
    live_note: str | None = None


class OwnerAccountOut(VpnAccountOut):
    """What a store owner sees for one of the store's customer accounts (the owner may renew them for the customer)."""

    customer_id: uuid.UUID
    customer_name: str | None = None
    is_own: bool = False  # True: the owner's own account; False: an account of one of the store's customers
    holder_label: str | None = None  # Core's words for whose account this is ("اکانت خودتان" / "مشتری: ...")


# ---------------------------------------------------------------- PG-10 account tools
class ToolOut(BaseModel):
    tool: str
    label: str
    write: bool
    available: bool
    reason: str | None = None  # Core's own words for "why not"


class UsagePointOut(BaseModel):
    at: str | None = None
    used_bytes: int


class UsageNodeOut(UsagePointOut):
    node_id: int | str


class UsageOut(BaseModel):
    period: str
    days: int
    points: list[UsagePointOut]
    by_node: list[UsageNodeOut] = []  # owner / admin only
    total_bytes: int


class PresenceOut(BaseModel):
    online_at: dt.datetime | None
    online_now: bool
    never_connected: bool
    remote_status: str | None = None
    lifetime_used_bytes: int | None = None
    last_synced_at: dt.datetime | None = None
    live: bool = True  # False = the panel did not answer; every panel number above is then empty
    note: str | None = None


class DeviceOut(BaseModel):
    hwid: str
    label: str
    platform: str | None = None
    first_seen: str | None = None
    last_seen: str | None = None


class DevicesOut(BaseModel):
    items: list[DeviceOut]
    count: int


class OnlineIpOut(BaseModel):
    node_id: int | str
    ip: str
    connections: int


class FetchOut(BaseModel):
    created_at: dt.datetime | str | None = None
    user_agent: str | None = None
    ip: str | None = None
    hwid: str | None = None


class ConnectionsOut(BaseModel):
    """Admin-only view (decision 5). Read live from the panel, never stored."""

    online_available: bool
    online_ips: list[OnlineIpOut]
    history_available: bool
    history_count: int
    history: list[FetchOut]
    limit: int
    offset: int


class ReasonIn(BaseModel):
    reason: str | None = None


class AccountAdjustIn(BaseModel):
    add_days: int = Field(default=0, ge=-MAX_DAYS, le=MAX_DAYS)
    add_traffic_gb: int = Field(default=0, ge=-MAX_TRAFFIC_GB, le=MAX_TRAFFIC_GB)
    reason: str
