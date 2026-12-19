# 18. Baseline schema: column-level inventory

## Purpose and evidence boundary

This inventory is mechanically extracted from `apps/api/alembic/versions/0001_initial_baseline.py` on branch `spec/code-derived-requirements`. It describes migration source declarations, not a live PostgreSQL catalog. It does not prove that the migration has been applied successfully or that runtime ORM metadata is identical. SQLAlchemy type expressions and defaults are transcribed as written; database-normalized types, implicit indexes, dialect behavior, and relationship-level ORM cascades require separate verification.

- Migration source SHA at extraction: `a065c12908026205f0523843efe4afcd16db2639`
- Tables parsed: **82**
- Explicit `op.create_index` calls: **193**
- Column declarations parsed: **980**

## Reading conventions

- `nullable`: literal `nullable=True/False` from each `sa.Column`; `unspecified` means the migration did not spell it out.
- `default`: literal `default` or `server_default` expression when present; `—` means none was found in the column declaration.
- `constraints`: table-level declarations extracted from the same `op.create_table` call. Indexes are listed separately in the migration and are not repeated per table here.
- This is a source inventory, not a recommendation that every current schema choice be retained in the redesign.

## Table and column inventory

### `audit_events`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `actor_id` | `sa.Uuid()` | True | `—` |
| `actor_type` | `sa.String(length=20)` | False | `—` |
| `action` | `sa.String(length=80)` | False | `—` |
| `entity_type` | `sa.String(length=50)` | True | `—` |
| `entity_id` | `sa.String(length=64)` | True | `—` |
| `store_id` | `sa.Uuid()` | True | `—` |
| `data` | `sa.JSON()` | True | `—` |
| `ip` | `sa.String(length=64)` | True | `—` |
| `correlation_id` | `sa.String(length=64)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

### `backup_runs`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `status` | `sa.String(length=20)` | False | `—` |
| `location` | `sa.String(length=300)` | True | `—` |
| `size` | `sa.BigInteger()` | True | `—` |
| `details` | `sa.Text()` | True | `—` |
| `target` | `sa.String(length=12)` | False | `"melorin"` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

### `bundles`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `name` | `sa.String(length=120)` | False | `—` |
| `selection_mode` | `sa.String(length=20)` | False | `—` |
| `balancing` | `sa.String(length=20)` | False | `"round_robin"` |
| `naming_mode` | `sa.String(length=20)` | False | `—` |
| `kind_label` | `sa.String(length=40)` | False | `""` |
| `is_enabled` | `sa.Boolean()` | False | `—` |
| `reseller_enabled` | `sa.Boolean()` | False | `—` |
| `sales_limit` | `sa.Integer()` | True | `—` |
| `sold_count` | `sa.Integer()` | False | `—` |
| `config` | `sa.JSON()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

### `feature_flags`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `key` | `sa.String(length=50)` | False | `—` |
| `scope_type` | `sa.String(length=20)` | False | `—` |
| `scope_id` | `sa.String(length=64)` | False | `—` |
| `enabled` | `sa.Boolean()` | False | `—` |
| `note` | `sa.String(length=500)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Unique constraints**
- `"key", "scope_type", "scope_id", name=op.f("uq_feature_flags_key_scope_type_scope_id"`

### `outbox_events`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `topic` | `sa.String(length=80)` | False | `—` |
| `payload` | `sa.JSON()` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `attempts` | `sa.Integer()` | False | `—` |
| `available_at` | `sa.DateTime(timezone=True)` | False | `—` |
| `locked_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `processed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `last_error` | `sa.Text()` | True | `—` |
| `dedup_key` | `sa.String(length=200)` | True | `—` |
| `correlation_id` | `sa.String(length=64)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Unique constraints**
- `"dedup_key", name=op.f("uq_outbox_events_dedup_key"`

### `panels`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `name` | `sa.String(length=100)` | False | `—` |
| `kind` | `sa.String(length=20)` | False | `—` |
| `base_url` | `sa.String(length=300)` | False | `—` |
| `credentials_enc` | `sa.Text()` | True | `—` |
| `config` | `sa.JSON()` | True | `—` |
| `is_enabled` | `sa.Boolean()` | False | `—` |
| `health_status` | `sa.String(length=20)` | False | `—` |
| `last_health_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `last_health_error` | `sa.Text()` | True | `—` |
| `capabilities` | `sa.JSON()` | True | `—` |
| `capabilities_checked_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `health_detail` | `sa.JSON()` | True | `—` |
| `webhook_secret_enc` | `sa.Text()` | True | `—` |
| `webhook_last_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `webhook_connected_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `subscription_check` | `sa.JSON()` | True | `—` |
| `subscription_checked_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `metrics_snapshot` | `sa.JSON()` | True | `—` |
| `metrics_snapshot_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `expired_cleanup_policy` | `sa.String(length=10)` | False | `"keep"` |
| `expected_retention_days` | `sa.Integer()` | True | `—` |
| `settings_drift` | `sa.JSON()` | True | `—` |
| `settings_drift_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

### `persons`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `public_id` | `sa.String(length=32)` | False | `—` |
| `status` | `sa.String(length=12)` | False | `—` |
| `central_user_id` | `sa.Uuid()` | True | `—` |
| `merged_into_id` | `sa.Uuid()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "merged_into_id" → "persons.id"

**Unique constraints**
- `"public_id", name=op.f("uq_persons_public_id"`

### `security_events`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `kind` | `sa.String(length=50)` | False | `—` |
| `user_id` | `sa.Uuid()` | True | `—` |
| `ip` | `sa.String(length=64)` | True | `—` |
| `data` | `sa.JSON()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

### `system_settings`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `key` | `sa.String(length=100)` | False | `—` |
| `value` | `sa.JSON()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Unique constraints**
- `"key", name=op.f("uq_system_settings_key"`

### `account_link_audits`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `person_id` | `sa.Uuid()` | True | `—` |
| `action` | `sa.String(length=48)` | False | `—` |
| `actor_id` | `sa.Uuid()` | True | `—` |
| `actor_type` | `sa.String(length=12)` | False | `—` |
| `operation_id` | `sa.Uuid()` | True | `—` |
| `before` | `sa.JSON()` | True | `—` |
| `after` | `sa.JSON()` | True | `—` |
| `reason` | `sa.String(length=500)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "person_id" → "persons.id"

### `bundle_members`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `bundle_id` | `sa.Uuid()` | False | `—` |
| `panel_id` | `sa.Uuid()` | False | `—` |
| `is_enabled` | `sa.Boolean()` | False | `—` |
| `sales_limit` | `sa.Integer()` | True | `—` |
| `sold_count` | `sa.Integer()` | False | `—` |
| `sort` | `sa.Integer()` | False | `—` |
| `label` | `sa.String(length=80)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "bundle_id" → "bundles.id"
- "panel_id" → "panels.id"

**Unique constraints**
- `"bundle_id", "panel_id", name=op.f("uq_bundle_members_bundle_id_panel_id"`

### `panel_nodes`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `panel_id` | `sa.Uuid()` | False | `—` |
| `remote_id` | `sa.Integer()` | False | `—` |
| `name` | `sa.String(length=120)` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `message` | `sa.Text()` | True | `—` |
| `xray_version` | `sa.String(length=40)` | True | `—` |
| `usage_coefficient` | `sa.Float()` | True | `—` |
| `last_seen_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `status_changed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `removed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "panel_id" → "panels.id"

**Unique constraints**
- `"panel_id", "remote_id", name="uq_panel_nodes_panel_remote"`

### `panel_orphans`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `panel_id` | `sa.Uuid()` | False | `—` |
| `username` | `sa.String(length=128)` | False | `—` |
| `remote_id` | `sa.Integer()` | True | `—` |
| `owner_username` | `sa.String(length=64)` | True | `—` |
| `snapshot` | `sa.JSON()` | True | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `note` | `sa.String(length=300)` | True | `—` |
| `first_seen_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `last_seen_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "panel_id" → "panels.id"

**Unique constraints**
- `"panel_id", "username", name="uq_panel_orphans_panel_username"`

### `products`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `code` | `sa.String(length=50)` | False | `—` |
| `name` | `sa.String(length=200)` | False | `—` |
| `description` | `sa.Text()` | True | `—` |
| `category` | `sa.String(length=100)` | True | `—` |
| `duration_days` | `sa.Integer()` | False | `—` |
| `traffic_gb` | `sa.Integer()` | False | `—` |
| `max_devices` | `sa.Integer()` | True | `—` |
| `specs` | `sa.JSON()` | True | `—` |
| `main_price` | `sa.BigInteger()` | False | `—` |
| `reseller_price` | `sa.BigInteger()` | False | `—` |
| `currency` | `sa.String(length=8)` | False | `—` |
| `is_active` | `sa.Boolean()` | False | `—` |
| `reseller_enabled` | `sa.Boolean()` | False | `"true"` |
| `is_test` | `sa.Boolean()` | False | `—` |
| `sort` | `sa.Integer()` | False | `—` |
| `archived_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `default_bundle_id` | `sa.Uuid()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "default_bundle_id" → "bundles.id"

**Unique constraints**
- `"code", name=op.f("uq_products_code"`

### `servers`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `name` | `sa.String(length=100)` | False | `—` |
| `panel_id` | `sa.Uuid()` | False | `—` |
| `location` | `sa.String(length=100)` | True | `—` |
| `capacity` | `sa.Integer()` | False | `—` |
| `allow_test` | `sa.Boolean()` | False | `—` |
| `is_enabled` | `sa.Boolean()` | False | `—` |
| `target` | `sa.JSON()` | True | `—` |
| `last_assigned_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `sellable` | `sa.Boolean()` | False | `sa.text("true")` |
| `sellable_reason` | `sa.String(length=300)` | True | `—` |
| `destination_health` | `sa.JSON()` | True | `—` |
| `capacity_source` | `sa.String(length=10)` | False | `"panel"` |
| `capacity_alert_level` | `sa.Integer()` | False | `"0"` |
| `capacity_checked_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "panel_id" → "panels.id"

### `users`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `display_name` | `sa.String(length=200)` | True | `—` |
| `email` | `sa.String(length=320)` | True | `—` |
| `password_hash` | `sa.String(length=255)` | True | `—` |
| `is_super_admin` | `sa.Boolean()` | False | `—` |
| `admin_roles` | `sa.JSON()` | False | `—` |
| `is_active` | `sa.Boolean()` | False | `—` |
| `is_guest` | `sa.Boolean()` | False | `—` |
| `locale` | `sa.String(length=8)` | False | `—` |
| `referral_code` | `sa.String(length=16)` | False | `—` |
| `totp_secret_enc` | `sa.String(length=500)` | True | `—` |
| `totp_enabled` | `sa.Boolean()` | False | `—` |
| `totp_last_counter` | `sa.Integer()` | True | `—` |
| `allowed_ips` | `sa.JSON()` | True | `—` |
| `archived_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `person_id` | `sa.Uuid()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "person_id" → "persons.id"

**Unique constraints**
- `"email", name=op.f("uq_users_email"`
- `"referral_code", name=op.f("uq_users_referral_code"`

### `account_consolidation_operations`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `target_person_id` | `sa.Uuid()` | False | `—` |
| `central_user_id` | `sa.Uuid()` | False | `—` |
| `source_user_ids` | `sa.JSON()` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `idempotency_key` | `sa.String(length=120)` | False | `—` |
| `initiated_by` | `sa.Uuid()` | True | `—` |
| `approved_by` | `sa.Uuid()` | True | `—` |
| `preflight` | `sa.JSON()` | True | `—` |
| `started_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `completed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `failure_reason` | `sa.String(length=500)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "approved_by" → "users.id"
- "central_user_id" → "users.id"
- "initiated_by" → "users.id"
- "target_person_id" → "persons.id"

**Unique constraints**
- `"idempotency_key", name=op.f("uq_account_consolidation_operations_idempotency_key"`

### `admin_invites`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `user_id` | `sa.Uuid()` | False | `—` |
| `token_hash` | `sa.String(length=64)` | False | `—` |
| `created_by` | `sa.Uuid()` | True | `—` |
| `expires_at` | `sa.DateTime(timezone=True)` | False | `—` |
| `used_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `revoked_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `attempts` | `sa.Integer()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "created_by" → "users.id"
- "user_id" → "users.id"

**Unique constraints**
- `"token_hash", name=op.f("uq_admin_invites_token_hash"`

### `bundle_products`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `bundle_id` | `sa.Uuid()` | False | `—` |
| `product_id` | `sa.Uuid()` | False | `—` |
| `main_price` | `sa.BigInteger()` | True | `—` |
| `reseller_price` | `sa.BigInteger()` | True | `—` |
| `is_listed` | `sa.Boolean()` | False | `—` |
| `sort` | `sa.Integer()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "bundle_id" → "bundles.id"
- "product_id" → "products.id"

**Unique constraints**
- `"bundle_id", "product_id", name=op.f("uq_bundle_products_bundle_id_product_id"`

### `identities`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `user_id` | `sa.Uuid()` | False | `—` |
| `person_id` | `sa.Uuid()` | True | `—` |
| `status` | `sa.String(length=10)` | False | `"active"` |
| `revoked_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `last_used_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `provider` | `sa.String(length=20)` | False | `—` |
| `subject` | `sa.String(length=320)` | False | `—` |
| `verified_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `data` | `sa.JSON()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "person_id" → "persons.id"
- "user_id" → "users.id"

**Unique constraints**
- `"provider", "subject", name=op.f("uq_identities_provider_subject"`

### `identity_link_reviews`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `email` | `sa.String(length=320)` | False | `—` |
| `source_user_id` | `sa.Uuid()` | False | `—` |
| `candidate_user_ids` | `sa.JSON()` | False | `—` |
| `provider` | `sa.String(length=20)` | False | `—` |
| `reason` | `sa.String(length=200)` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `resolved_by` | `sa.Uuid()` | True | `—` |
| `resolution_note` | `sa.String(length=500)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "source_user_id" → "users.id"

### `product_templates`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `panel_id` | `sa.Uuid()` | False | `—` |
| `product_id` | `sa.Uuid()` | False | `—` |
| `remote_template_id` | `sa.Integer()` | False | `—` |
| `name` | `sa.String(length=120)` | True | `—` |
| `managed` | `sa.Boolean()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "panel_id" → "panels.id"
- "product_id" → "products.id"

**Unique constraints**
- `"panel_id", "product_id", name="uq_product_templates_panel_product"`

### `stores`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `kind` | `sa.String(length=20)` | False | `—` |
| `name` | `sa.String(length=200)` | False | `—` |
| `slug` | `sa.String(length=80)` | False | `—` |
| `owner_user_id` | `sa.Uuid()` | True | `—` |
| `parent_store_id` | `sa.Uuid()` | True | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `currency` | `sa.String(length=8)` | False | `—` |
| `branding` | `sa.JSON()` | True | `—` |
| `bot_messages` | `sa.JSON()` | True | `—` |
| `bot_token_enc` | `sa.String(length=500)` | True | `—` |
| `bot_username` | `sa.String(length=100)` | True | `—` |
| `domain` | `sa.String(length=255)` | True | `—` |
| `bot_enabled` | `sa.Boolean()` | False | `sa.text("true")` |
| `site_enabled` | `sa.Boolean()` | False | `sa.text("true")` |
| `bot_status` | `sa.String(length=20)` | True | `—` |
| `bot_status_detail` | `sa.String(length=300)` | True | `—` |
| `bot_seen_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `vpn_notice_settings` | `sa.JSON()` | True | `—` |
| `suspend_policy` | `sa.String(length=20)` | False | `sa.text("'none'")` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "owner_user_id" → "users.id"
- "parent_store_id" → "stores.id"

**Unique constraints**
- `"domain", name=op.f("uq_stores_domain"`
- `"slug", name=op.f("uq_stores_slug"`

### `terms_acceptances`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `user_id` | `sa.Uuid()` | False | `—` |
| `document` | `sa.String(length=20)` | False | `—` |
| `version` | `sa.String(length=20)` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "user_id" → "users.id"

### `account_link_operations`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `person_id` | `sa.Uuid()` | False | `—` |
| `user_id` | `sa.Uuid()` | False | `—` |
| `provider` | `sa.String(length=20)` | False | `—` |
| `operation_type` | `sa.String(length=12)` | False | `—` |
| `status` | `sa.String(length=24)` | False | `—` |
| `token_hash` | `sa.String(length=64)` | True | `—` |
| `subject_ref` | `sa.String(length=320)` | True | `—` |
| `conflict_person_id` | `sa.Uuid()` | True | `—` |
| `store_id` | `sa.Uuid()` | True | `—` |
| `expires_at` | `sa.DateTime(timezone=True)` | False | `—` |
| `completed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `data` | `sa.JSON()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "conflict_person_id" → "persons.id"
- "person_id" → "persons.id"
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"token_hash", name=op.f("uq_account_link_operations_token_hash"`

### `api_credentials`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `name` | `sa.String(length=100)` | False | `—` |
| `key_prefix` | `sa.String(length=16)` | False | `—` |
| `key_hash` | `sa.String(length=64)` | False | `—` |
| `scopes` | `sa.JSON()` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `rate_limit_per_minute` | `sa.Integer()` | False | `—` |
| `ip_allowlist` | `sa.JSON()` | True | `—` |
| `created_by` | `sa.Uuid()` | True | `—` |
| `rotated_from_id` | `sa.Uuid()` | True | `—` |
| `revoked_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `expires_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `last_used_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"

**Unique constraints**
- `"key_hash", name=op.f("uq_api_credentials_key_hash"`

### `bank_sms_sources`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `bank` | `sa.String(length=30)` | False | `—` |
| `is_enabled` | `sa.Boolean()` | False | `—` |
| `auto_verify` | `sa.Boolean()` | False | `—` |
| `token_hash` | `sa.String(length=64)` | True | `—` |
| `token_hint` | `sa.String(length=8)` | True | `—` |
| `senders` | `sa.JSON()` | True | `—` |
| `settings` | `sa.JSON()` | True | `—` |
| `last_received_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `updated_by` | `sa.Uuid()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"

**Unique constraints**
- `"store_id", name=op.f("uq_bank_sms_sources_store_id"`

### `bot_store_bindings`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `bot_key` | `sa.String(length=120)` | False | `—` |
| `bot_username` | `sa.String(length=100)` | True | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `owner_user_id` | `sa.Uuid()` | False | `—` |
| `bot_kind` | `sa.String(length=20)` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `config` | `sa.JSON()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "owner_user_id" → "users.id"
- "store_id" → "stores.id"

**Unique constraints**
- `"bot_key", name=op.f("uq_bot_store_bindings_bot_key"`
- `"store_id", name=op.f("uq_bot_store_bindings_store_id"`

### `broadcasts`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `sender_user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `audience` | `sa.String(length=30)` | False | `—` |
| `title` | `sa.String(length=200)` | False | `—` |
| `body` | `sa.Text()` | False | `—` |
| `recipients` | `sa.Integer()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "sender_user_id" → "users.id"
- "store_id" → "stores.id"

### `bulk_operations`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `panel_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | True | `—` |
| `kind` | `sa.String(length=24)` | False | `—` |
| `params` | `sa.JSON()` | True | `—` |
| `selection` | `sa.JSON()` | True | `—` |
| `reason` | `sa.String(length=300)` | True | `—` |
| `origin` | `sa.String(length=20)` | False | `—` |
| `status` | `sa.String(length=12)` | False | `—` |
| `total` | `sa.Integer()` | False | `—` |
| `succeeded` | `sa.Integer()` | False | `—` |
| `failed` | `sa.Integer()` | False | `—` |
| `skipped` | `sa.Integer()` | False | `—` |
| `sample` | `sa.JSON()` | True | `—` |
| `error` | `sa.String(length=300)` | True | `—` |
| `created_by` | `sa.Uuid()` | True | `—` |
| `confirmed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `started_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `finished_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `expires_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `lease_until` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "created_by" → "users.id"
- "panel_id" → "panels.id"
- "store_id" → "stores.id"

### `commission_clawbacks`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `referrer_user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `currency` | `sa.String(length=8)` | False | `—` |
| `outstanding` | `sa.BigInteger()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "referrer_user_id" → "users.id"
- "store_id" → "stores.id"

**Unique constraints**
- ` "referrer_user_id", "store_id", "currency", name=op.f("uq_commission_clawbacks_referrer_user_id_store_id_currency"`

### `commission_rules`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `product_id` | `sa.Uuid()` | True | `—` |
| `kind` | `sa.String(length=20)` | False | `—` |
| `model` | `sa.String(length=10)` | False | `—` |
| `value` | `sa.BigInteger()` | False | `—` |
| `max_amount` | `sa.BigInteger()` | True | `—` |
| `is_active` | `sa.Boolean()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "product_id" → "products.id"
- "store_id" → "stores.id"

**Unique constraints**
- `"store_id", "product_id", "kind", name=op.f("uq_commission_rules_store_id_product_id_kind"`

### `coupons`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `code` | `sa.String(length=50)` | False | `—` |
| `owner_key` | `sa.String(length=64)` | False | `—` |
| `store_id` | `sa.Uuid()` | True | `—` |
| `scope` | `sa.String(length=10)` | False | `—` |
| `allowed_store_ids` | `sa.JSON()` | True | `—` |
| `allowed_store_kinds` | `sa.JSON()` | True | `—` |
| `product_ids` | `sa.JSON()` | True | `—` |
| `creator_type` | `sa.String(length=10)` | False | `—` |
| `creator_id` | `sa.Uuid()` | True | `—` |
| `funded_by` | `sa.String(length=10)` | False | `—` |
| `percent_bp` | `sa.Integer()` | False | `—` |
| `fixed` | `sa.BigInteger()` | False | `—` |
| `max_discount` | `sa.BigInteger()` | True | `—` |
| `min_amount` | `sa.BigInteger()` | False | `—` |
| `currency` | `sa.String(length=8)` | True | `—` |
| `starts_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `ends_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `max_redemptions` | `sa.Integer()` | True | `—` |
| `per_customer_limit` | `sa.Integer()` | True | `—` |
| `redemptions` | `sa.Integer()` | False | `—` |
| `combinable` | `sa.Boolean()` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"

**Unique constraints**
- `"owner_key", "code", name=op.f("uq_coupons_owner_key_code"`

### `file_objects`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `owner_user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | True | `—` |
| `purpose` | `sa.String(length=30)` | False | `—` |
| `storage_key` | `sa.String(length=300)` | False | `—` |
| `content_type` | `sa.String(length=100)` | False | `—` |
| `size` | `sa.BigInteger()` | False | `—` |
| `sha256` | `sa.String(length=64)` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "owner_user_id" → "users.id"
- "store_id" → "stores.id"

### `ledger_transactions`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `kind` | `sa.String(length=40)` | False | `—` |
| `idempotency_key` | `sa.String(length=200)` | False | `—` |
| `store_id` | `sa.Uuid()` | True | `—` |
| `order_id` | `sa.Uuid()` | True | `—` |
| `payment_id` | `sa.Uuid()` | True | `—` |
| `reverses_id` | `sa.Uuid()` | True | `—` |
| `actor_id` | `sa.Uuid()` | True | `—` |
| `currency` | `sa.String(length=8)` | False | `—` |
| `memo` | `sa.String(length=500)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "reverses_id" → "ledger_transactions.id"
- "store_id" → "stores.id"

**Unique constraints**
- `"idempotency_key", name=op.f("uq_ledger_transactions_idempotency_key"`

**Check constraints**
- `"reverses_id IS NULL OR reverses_id <> id", name=op.f("ck_ledger_transactions_not_self_reversal"`

### `loyalty_accounts`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `user_id` | `sa.Uuid()` | False | `—` |
| `balance` | `sa.BigInteger()` | False | `—` |
| `lifetime_earned` | `sa.BigInteger()` | False | `—` |
| `debt` | `sa.BigInteger()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"store_id", "user_id", name=op.f("uq_loyalty_accounts_store_id_user_id"`

**Check constraints**
- `"balance >= 0 AND debt >= 0", name=op.f("ck_loyalty_accounts_non_negative"`

### `loyalty_programs`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `is_enabled` | `sa.Boolean()` | False | `—` |
| `earn_unit` | `sa.BigInteger()` | False | `—` |
| `points_per_unit` | `sa.Integer()` | False | `—` |
| `max_points_per_order` | `sa.Integer()` | True | `—` |
| `first_order_bonus` | `sa.Integer()` | False | `—` |
| `referral_bonus` | `sa.Integer()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"

**Unique constraints**
- `"store_id", name=op.f("uq_loyalty_programs_store_id"`

### `loyalty_rewards`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `name` | `sa.String(length=128)` | False | `—` |
| `description` | `sa.Text()` | True | `—` |
| `kind` | `sa.String(length=20)` | False | `—` |
| `value` | `sa.BigInteger()` | False | `—` |
| `cost_points` | `sa.Integer()` | False | `—` |
| `stock` | `sa.Integer()` | True | `—` |
| `per_user_limit` | `sa.Integer()` | True | `—` |
| `redeemed_count` | `sa.Integer()` | False | `—` |
| `sort_order` | `sa.Integer()` | False | `—` |
| `is_active` | `sa.Boolean()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"

### `loyalty_tiers`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `name` | `sa.String(length=64)` | False | `—` |
| `min_points` | `sa.Integer()` | False | `—` |
| `multiplier_bp` | `sa.Integer()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"

**Unique constraints**
- `"store_id", "min_points", name=op.f("uq_loyalty_tiers_store_id_min_points"`

### `notifications`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | True | `—` |
| `kind` | `sa.String(length=50)` | False | `—` |
| `title` | `sa.String(length=200)` | False | `—` |
| `body` | `sa.Text()` | False | `—` |
| `dedup_key` | `sa.String(length=200)` | True | `—` |
| `telegram_status` | `sa.String(length=20)` | False | `—` |
| `read_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"dedup_key", name=op.f("uq_notifications_dedup_key"`

### `orders`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `number` | `sa.String(length=6)` | False | `—` |
| `user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `product_id` | `sa.Uuid()` | False | `—` |
| `kind` | `sa.String(length=20)` | False | `—` |
| `renewal_mode` | `sa.String(length=10)` | False | `"replace"` |
| `vpn_account_id` | `sa.Uuid()` | True | `—` |
| `bundle_id` | `sa.Uuid()` | True | `—` |
| `selected_panel_id` | `sa.Uuid()` | True | `—` |
| `allocated_server_id` | `sa.Uuid()` | True | `—` |
| `requested_account_name` | `sa.String(length=64)` | True | `—` |
| `status` | `sa.String(length=30)` | False | `—` |
| `payment_method` | `sa.String(length=20)` | False | `—` |
| `channel` | `sa.String(length=20)` | False | `—` |
| `currency` | `sa.String(length=8)` | False | `—` |
| `unit_price` | `sa.BigInteger()` | False | `—` |
| `discount` | `sa.BigInteger()` | False | `—` |
| `total` | `sa.BigInteger()` | False | `—` |
| `reseller_cost` | `sa.BigInteger()` | True | `—` |
| `coupon_code` | `sa.String(length=50)` | True | `—` |
| `pricing_snapshot` | `sa.JSON()` | False | `—` |
| `product_snapshot` | `sa.JSON()` | False | `—` |
| `idempotency_key` | `sa.String(length=100)` | True | `—` |
| `provisioning_attempts` | `sa.Integer()` | False | `—` |
| `needs_review` | `sa.Boolean()` | False | `—` |
| `last_error` | `sa.Text()` | True | `—` |
| `paid_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `completed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "allocated_server_id" → "servers.id"
- "bundle_id" → "bundles.id"
- "product_id" → "products.id"
- "selected_panel_id" → "panels.id"
- "store_id" → "stores.id"
- "user_id" → "users.id"
- "vpn_account_id" → "vpn_accounts.id"

**Unique constraints**
- `"number", name=op.f("uq_orders_number"`
- `"user_id", "store_id", "idempotency_key", name=op.f("uq_orders_user_id_store_id_idempotency_key"`

### `panel_admin_change_requests`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `requested_by` | `sa.Uuid()` | True | `—` |
| `changes` | `sa.JSON()` | False | `—` |
| `message` | `sa.String(length=500)` | True | `—` |
| `status` | `sa.String(length=12)` | False | `—` |
| `reviewed_by` | `sa.Uuid()` | True | `—` |
| `reviewed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `review_note` | `sa.String(length=500)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "requested_by" → "users.id"
- "reviewed_by" → "users.id"
- "store_id" → "stores.id"

### `panel_admins`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `panel_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `username` | `sa.String(length=34)` | False | `—` |
| `password_enc` | `sa.Text()` | True | `—` |
| `remote_id` | `sa.Integer()` | True | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `last_error` | `sa.Text()` | True | `—` |
| `synced_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `adopted_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `profile` | `sa.JSON()` | True | `—` |
| `profile_synced` | `sa.Boolean()` | False | `—` |
| `data_limit_bytes` | `sa.BigInteger()` | True | `—` |
| `usage_snapshot` | `sa.JSON()` | True | `—` |
| `usage_checked_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `governance_error` | `sa.String(length=300)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "panel_id" → "panels.id"
- "store_id" → "stores.id"

**Unique constraints**
- `"panel_id", "store_id", name="uq_panel_admins_panel_store"`

### `referral_relationships`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `referrer_user_id` | `sa.Uuid()` | False | `—` |
| `referred_user_id` | `sa.Uuid()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "referred_user_id" → "users.id"
- "referrer_user_id" → "users.id"
- "store_id" → "stores.id"

**Unique constraints**
- `"store_id", "referred_user_id", name=op.f("uq_referral_relationships_store_id_referred_user_id"`

### `refresh_tokens`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `user_id` | `sa.Uuid()` | False | `—` |
| `token_hash` | `sa.String(length=64)` | False | `—` |
| `family_id` | `sa.Uuid()` | False | `—` |
| `expires_at` | `sa.DateTime(timezone=True)` | False | `—` |
| `revoked_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `user_agent` | `sa.String(length=300)` | True | `—` |
| `channel` | `sa.String(length=10)` | True | `—` |
| `store_id` | `sa.Uuid()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"token_hash", name=op.f("uq_refresh_tokens_token_hash"`

### `reseller_applications`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `user_id` | `sa.Uuid()` | False | `—` |
| `store_name` | `sa.String(length=200)` | False | `—` |
| `message` | `sa.Text()` | True | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `reviewed_by` | `sa.Uuid()` | True | `—` |
| `reviewed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `target_store_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | True | `—` |
| `domain` | `sa.String(length=255)` | True | `—` |
| `bot_token_enc` | `sa.String(length=500)` | True | `—` |
| `bot_key` | `sa.String(length=120)` | True | `—` |
| `bot_username` | `sa.String(length=100)` | True | `—` |
| `bot_verified` | `sa.Boolean()` | False | `—` |
| `review_reason` | `sa.String(length=500)` | True | `—` |
| `approved_debt_limit` | `sa.BigInteger()` | True | `—` |
| `domain_verified_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `domain_method` | `sa.String(length=10)` | True | `—` |
| `verify_attempts` | `sa.Integer()` | False | `"0"` |
| `verify_next_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `verify_error` | `sa.String(length=200)` | True | `—` |
| `auto_approved` | `sa.Boolean()` | False | `sa.text("false")` |
| `recheck_next_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `recheck_failures` | `sa.Integer()` | False | `"0"` |
| `recheck_error` | `sa.String(length=200)` | True | `—` |
| `identity_lost_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "reviewed_by" → "users.id"
- "store_id" → "stores.id"
- "target_store_id" → "stores.id"
- "user_id" → "users.id"

### `reseller_profiles`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `user_id` | `sa.Uuid()` | False | `—` |
| `debt_limit` | `sa.BigInteger()` | False | `—` |
| `api_enabled` | `sa.Boolean()` | False | `—` |
| `sales_enabled` | `sa.Boolean()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"store_id", name=op.f("uq_reseller_profiles_store_id"`

### `store_bundle_prices`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `bundle_id` | `sa.Uuid()` | False | `—` |
| `product_id` | `sa.Uuid()` | False | `—` |
| `customer_price` | `sa.BigInteger()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "bundle_id" → "bundles.id"
- "product_id" → "products.id"
- "store_id" → "stores.id"

**Unique constraints**
- `"store_id", "bundle_id", "product_id", name=op.f("uq_store_bundle_prices_store_id_bundle_id_product_id"`

### `store_bundles`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `bundle_id` | `sa.Uuid()` | False | `—` |
| `is_enabled` | `sa.Boolean()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "bundle_id" → "bundles.id"
- "store_id" → "stores.id"

**Unique constraints**
- `"store_id", "bundle_id", name=op.f("uq_store_bundles_store_id_bundle_id"`

### `store_memberships`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `user_id` | `sa.Uuid()` | False | `—` |
| `role` | `sa.String(length=20)` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `note` | `sa.String(length=500)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"store_id", "user_id", name=op.f("uq_store_memberships_store_id_user_id"`

### `store_payment_configurations`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `provider` | `sa.String(length=30)` | False | `—` |
| `is_enabled` | `sa.Boolean()` | False | `—` |
| `public_config` | `sa.JSON()` | True | `—` |
| `secret_enc` | `sa.Text()` | True | `—` |
| `updated_by` | `sa.Uuid()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"

**Unique constraints**
- `"store_id", "provider", name=op.f("uq_store_payment_configurations_store_id_provider"`

### `store_products`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `product_id` | `sa.Uuid()` | False | `—` |
| `is_enabled` | `sa.Boolean()` | False | `—` |
| `customer_price` | `sa.BigInteger()` | True | `—` |
| `is_listed` | `sa.Boolean()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "product_id" → "products.id"
- "store_id" → "stores.id"

**Unique constraints**
- `"store_id", "product_id", name=op.f("uq_store_products_store_id_product_id"`

### `telegram_event_destinations`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | True | `—` |
| `chat_id` | `sa.String(length=50)` | False | `—` |
| `topics` | `sa.JSON()` | True | `—` |
| `is_enabled` | `sa.Boolean()` | False | `—` |
| `note` | `sa.Text()` | True | `—` |
| `last_sent_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `last_error` | `sa.String(length=300)` | True | `—` |
| `last_error_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"

**Unique constraints**
- `"store_id", name=op.f("uq_telegram_event_destinations_store_id"`

### `telegram_login_sessions`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `public_id` | `sa.String(length=24)` | False | `—` |
| `secret_hash` | `sa.String(length=64)` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `status` | `sa.String(length=12)` | False | `—` |
| `match_code` | `sa.String(length=2)` | False | `—` |
| `decoys` | `sa.JSON()` | False | `—` |
| `attempts` | `sa.Integer()` | False | `—` |
| `req_ip` | `sa.String(length=64)` | True | `—` |
| `req_device` | `sa.String(length=120)` | True | `—` |
| `req_ua` | `sa.String(length=300)` | True | `—` |
| `scanned_telegram_id` | `sa.BigInteger()` | True | `—` |
| `user_id` | `sa.Uuid()` | True | `—` |
| `deny_reason` | `sa.String(length=40)` | True | `—` |
| `expires_at` | `sa.DateTime(timezone=True)` | False | `—` |
| `decided_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `consumed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `device_key_hash` | `sa.String(length=64)` | True | `—` |
| `remember` | `sa.Boolean()` | False | `—` |
| `auto_level` | `sa.String(length=12)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"public_id", name=op.f("uq_telegram_login_sessions_public_id"`

### `tickets`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `number` | `sa.String(length=6)` | False | `—` |
| `subject` | `sa.String(length=200)` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `priority` | `sa.String(length=10)` | False | `"normal"` |
| `department` | `sa.String(length=50)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"
- "user_id" → "users.id"

### `trusted_devices`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `telegram_id` | `sa.BigInteger()` | False | `—` |
| `key_hash` | `sa.String(length=64)` | False | `—` |
| `label` | `sa.String(length=120)` | True | `—` |
| `last_ip` | `sa.String(length=64)` | True | `—` |
| `uses` | `sa.Integer()` | False | `—` |
| `last_seen_at` | `sa.DateTime(timezone=True)` | False | `—` |
| `expires_at` | `sa.DateTime(timezone=True)` | False | `—` |
| `revoked_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"key_hash", name=op.f("uq_trusted_devices_key_hash"`

### `verification_codes`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `purpose` | `sa.String(length=30)` | False | `—` |
| `target` | `sa.String(length=320)` | False | `—` |
| `code_hash` | `sa.String(length=64)` | False | `—` |
| `user_id` | `sa.Uuid()` | True | `—` |
| `store_id` | `sa.Uuid()` | True | `—` |
| `attempts` | `sa.Integer()` | False | `—` |
| `expires_at` | `sa.DateTime(timezone=True)` | False | `—` |
| `used_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"
- "user_id" → "users.id"

### `wallets`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `kind` | `sa.String(length=20)` | False | `—` |
| `currency` | `sa.String(length=8)` | False | `—` |
| `balance` | `sa.BigInteger()` | False | `—` |
| `status` | `sa.String(length=12)` | False | `"active"` |
| `consolidated_into_id` | `sa.Uuid()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "consolidated_into_id" → "wallets.id"
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"user_id", "store_id", "kind", "currency", name=op.f("uq_wallets_user_id_store_id_kind_currency"`

**Check constraints**
- `"status IN ('active', 'consolidated'`

### `webhook_endpoints`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `url` | `sa.String(length=500)` | False | `—` |
| `description` | `sa.String(length=200)` | True | `—` |
| `events` | `sa.JSON()` | False | `—` |
| `secret_enc` | `sa.Text()` | False | `—` |
| `previous_secret_enc` | `sa.Text()` | True | `—` |
| `previous_secret_expires_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `consecutive_failures` | `sa.Integer()` | False | `—` |
| `created_by` | `sa.Uuid()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "store_id" → "stores.id"

### `account_link_evidence`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `operation_id` | `sa.Uuid()` | False | `—` |
| `evidence_type` | `sa.String(length=32)` | False | `—` |
| `subject_reference` | `sa.String(length=320)` | True | `—` |
| `result` | `sa.String(length=12)` | False | `—` |
| `verified_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `data` | `sa.JSON()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "operation_id" → "account_link_operations.id"

### `admin_tasks`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `kind` | `sa.String(length=40)` | False | `—` |
| `application_id` | `sa.Uuid()` | True | `—` |
| `store_id` | `sa.Uuid()` | True | `—` |
| `title` | `sa.String(length=200)` | False | `—` |
| `detail` | `sa.Text()` | False | `—` |
| `status` | `sa.String(length=10)` | False | `—` |
| `done_by` | `sa.Uuid()` | True | `—` |
| `done_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "application_id" → "reseller_applications.id"
- "done_by" → "users.id"
- "store_id" → "stores.id"

**Unique constraints**
- `"kind", "application_id", name="uq_admin_tasks_kind_application"`

### `commissions`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `order_id` | `sa.Uuid()` | False | `—` |
| `referrer_user_id` | `sa.Uuid()` | False | `—` |
| `referred_user_id` | `sa.Uuid()` | False | `—` |
| `kind` | `sa.String(length=20)` | False | `—` |
| `amount` | `sa.BigInteger()` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `ledger_tx_id` | `sa.Uuid()` | True | `—` |
| `reversed_amount` | `sa.BigInteger()` | False | `—` |
| `offset_amount` | `sa.BigInteger()` | False | `—` |
| `currency` | `sa.String(length=8)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "order_id" → "orders.id"
- "referred_user_id" → "users.id"
- "referrer_user_id" → "users.id"
- "store_id" → "stores.id"

**Unique constraints**
- `"order_id", "kind", name=op.f("uq_commissions_order_id_kind"`

### `coupon_redemptions`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `coupon_id` | `sa.Uuid()` | False | `—` |
| `order_id` | `sa.Uuid()` | False | `—` |
| `user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `amount` | `sa.BigInteger()` | False | `—` |
| `currency` | `sa.String(length=8)` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "coupon_id" → "coupons.id"
- "order_id" → "orders.id"
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"coupon_id", "order_id", name=op.f("uq_coupon_redemptions_coupon_id_order_id"`

### `ledger_entries`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `transaction_id` | `sa.Uuid()` | False | `—` |
| `account` | `sa.String(length=120)` | False | `—` |
| `wallet_id` | `sa.Uuid()` | True | `—` |
| `amount` | `sa.BigInteger()` | False | `—` |
| `balance_after` | `sa.BigInteger()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "transaction_id" → "ledger_transactions.id"
- "wallet_id" → "wallets.id"

**Check constraints**
- `"amount <> 0", name=op.f("ck_ledger_entries_amount_nonzero"`

### `loyalty_redemptions`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `user_id` | `sa.Uuid()` | False | `—` |
| `reward_id` | `sa.Uuid()` | False | `—` |
| `points_spent` | `sa.Integer()` | False | `—` |
| `value` | `sa.BigInteger()` | False | `—` |
| `currency` | `sa.String(length=8)` | False | `—` |
| `ledger_tx_id` | `sa.Uuid()` | True | `—` |
| `points_tx_id` | `sa.Uuid()` | True | `—` |
| `idempotency_key` | `sa.String(length=100)` | False | `—` |
| `created_by` | `sa.Uuid()` | True | `—` |
| `completed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "reward_id" → "loyalty_rewards.id"
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"store_id", "user_id", "idempotency_key", name=op.f("uq_loyalty_redemptions_store_id_user_id_idempotency_key"`

### `loyalty_transactions`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `user_id` | `sa.Uuid()` | False | `—` |
| `account_id` | `sa.Uuid()` | False | `—` |
| `kind` | `sa.String(length=24)` | False | `—` |
| `amount` | `sa.BigInteger()` | False | `—` |
| `balance_after` | `sa.BigInteger()` | False | `—` |
| `order_id` | `sa.Uuid()` | True | `—` |
| `reward_id` | `sa.Uuid()` | True | `—` |
| `reverses_id` | `sa.Uuid()` | True | `—` |
| `idempotency_key` | `sa.String(length=200)` | False | `—` |
| `memo` | `sa.String(length=255)` | True | `—` |
| `actor_id` | `sa.Uuid()` | True | `—` |
| `debt_recovered` | `sa.BigInteger()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "account_id" → "loyalty_accounts.id"
- "order_id" → "orders.id"
- "reverses_id" → "loyalty_transactions.id"
- "reward_id" → "loyalty_rewards.id"
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"idempotency_key", name=op.f("uq_loyalty_transactions_idempotency_key"`

### `order_state_transitions`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `order_id` | `sa.Uuid()` | False | `—` |
| `from_status` | `sa.String(length=30)` | False | `—` |
| `to_status` | `sa.String(length=30)` | False | `—` |
| `reason` | `sa.String(length=500)` | True | `—` |
| `actor_id` | `sa.Uuid()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "order_id" → "orders.id"

### `payments`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `purpose` | `sa.String(length=20)` | False | `—` |
| `order_id` | `sa.Uuid()` | True | `—` |
| `provider` | `sa.String(length=30)` | False | `—` |
| `amount` | `sa.BigInteger()` | False | `—` |
| `currency` | `sa.String(length=8)` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `external_ref` | `sa.String(length=200)` | True | `—` |
| `receipt_file_id` | `sa.Uuid()` | True | `—` |
| `reviewed_by` | `sa.Uuid()` | True | `—` |
| `reviewed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `idempotency_key` | `sa.String(length=100)` | True | `—` |
| `meta` | `sa.JSON()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "order_id" → "orders.id"
- "receipt_file_id" → "file_objects.id"
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"provider", "external_ref", name=op.f("uq_payments_provider_external_ref"`
- `"user_id", "store_id", "idempotency_key", name=op.f("uq_payments_user_id_store_id_idempotency_key"`

**Check constraints**
- `"amount > 0", name=op.f("ck_payments_amount_positive"`
- ` "status IN ('pending', 'awaiting_review', 'succeeded', 'failed', 'cancelled', 'refunded'`

### `test_account_grants`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `order_id` | `sa.Uuid()` | False | `—` |
| `identity_keys` | `sa.JSON()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "order_id" → "orders.id"
- "store_id" → "stores.id"
- "user_id" → "users.id"

### `ticket_messages`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `ticket_id` | `sa.Uuid()` | False | `—` |
| `author_id` | `sa.Uuid()` | False | `—` |
| `is_staff` | `sa.Boolean()` | False | `—` |
| `is_internal` | `sa.Boolean()` | False | `"false"` |
| `body` | `sa.Text()` | False | `—` |
| `edited_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `attachment_id` | `sa.Uuid()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "attachment_id" → "file_objects.id"
- "author_id" → "users.id"
- "ticket_id" → "tickets.id"

### `vpn_accounts`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `username` | `sa.String(length=64)` | False | `—` |
| `user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `order_id` | `sa.Uuid()` | False | `—` |
| `product_id` | `sa.Uuid()` | False | `—` |
| `server_id` | `sa.Uuid()` | True | `—` |
| `panel_id` | `sa.Uuid()` | True | `—` |
| `panel_ref` | `sa.String(length=200)` | True | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `is_test` | `sa.Boolean()` | False | `—` |
| `sold_expires_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `sold_traffic_bytes` | `sa.BigInteger()` | False | `—` |
| `delivery_snapshot` | `sa.JSON()` | True | `—` |
| `near_expiry_notified` | `sa.Boolean()` | False | `—` |
| `traffic_notified_level` | `sa.Integer()` | False | `"0"` |
| `last_synced_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `sync_error_count` | `sa.Integer()` | False | `"0"` |
| `archived_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `queued_plan` | `sa.JSON()` | True | `—` |
| `placement` | `sa.JSON()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "order_id" → "orders.id"
- "panel_id" → "panels.id"
- "product_id" → "products.id"
- "server_id" → "servers.id"
- "store_id" → "stores.id"
- "user_id" → "users.id"

**Unique constraints**
- `"username", name=op.f("uq_vpn_accounts_username"`

### `wallet_transfers`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `consolidation_id` | `sa.Uuid()` | False | `—` |
| `source_wallet_id` | `sa.Uuid()` | False | `—` |
| `target_wallet_id` | `sa.Uuid()` | False | `—` |
| `amount` | `sa.BigInteger()` | False | `—` |
| `currency` | `sa.String(length=8)` | False | `—` |
| `ledger_transaction_id` | `sa.Uuid()` | True | `—` |
| `status` | `sa.String(length=12)` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "consolidation_id" → "account_consolidation_operations.id"
- "ledger_transaction_id" → "ledger_transactions.id"
- "source_wallet_id" → "wallets.id"
- "target_wallet_id" → "wallets.id"

### `webhook_deliveries`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `endpoint_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `event_id` | `sa.String(length=64)` | False | `—` |
| `event_type` | `sa.String(length=60)` | False | `—` |
| `payload` | `sa.JSON()` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `attempts` | `sa.Integer()` | False | `—` |
| `next_attempt_at` | `sa.DateTime(timezone=True)` | False | `—` |
| `last_status_code` | `sa.Integer()` | True | `—` |
| `last_error` | `sa.Text()` | True | `—` |
| `last_response_ms` | `sa.Integer()` | True | `—` |
| `delivered_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "endpoint_id" → "webhook_endpoints.id"

**Unique constraints**
- `"endpoint_id", "event_id", name=op.f("uq_webhook_deliveries_endpoint_id_event_id"`

### `account_returns`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `user_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `order_id` | `sa.Uuid()` | False | `—` |
| `vpn_account_id` | `sa.Uuid()` | False | `—` |
| `used_bytes` | `sa.BigInteger()` | False | `—` |
| `limit_bytes` | `sa.BigInteger()` | False | `—` |
| `amount` | `sa.BigInteger()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "order_id" → "orders.id"
- "store_id" → "stores.id"
- "user_id" → "users.id"
- "vpn_account_id" → "vpn_accounts.id"

**Unique constraints**
- `"order_id", name=op.f("uq_account_returns_order_id"`

### `bank_sms_messages`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `store_id` | `sa.Uuid()` | False | `—` |
| `source_id` | `sa.Uuid()` | True | `—` |
| `fingerprint` | `sa.String(length=64)` | False | `—` |
| `serial` | `sa.String(length=64)` | True | `—` |
| `direction` | `sa.String(length=12)` | True | `—` |
| `amount_rial` | `sa.BigInteger()` | True | `—` |
| `balance_rial` | `sa.BigInteger()` | True | `—` |
| `occurred_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `sender` | `sa.String(length=64)` | True | `—` |
| `raw_text` | `sa.Text()` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `payment_id` | `sa.Uuid()` | True | `—` |
| `matched_by` | `sa.String(length=10)` | True | `—` |
| `note` | `sa.String(length=300)` | True | `—` |
| `balance_gap` | `sa.Boolean()` | False | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "payment_id" → "payments.id"
- "source_id" → "bank_sms_sources.id"
- "store_id" → "stores.id"

**Unique constraints**
- `"payment_id", name=op.f("uq_bank_sms_messages_payment_id"`
- `"store_id", "fingerprint", name=op.f("uq_bank_sms_messages_store_id_fingerprint"`

### `bulk_operation_items`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `operation_id` | `sa.Uuid()` | False | `—` |
| `vpn_account_id` | `sa.Uuid()` | False | `—` |
| `username` | `sa.String(length=64)` | False | `—` |
| `panel_ref` | `sa.String(length=200)` | True | `—` |
| `target` | `sa.JSON()` | True | `—` |
| `status` | `sa.String(length=10)` | False | `—` |
| `attempts` | `sa.Integer()` | False | `—` |
| `error` | `sa.String(length=300)` | True | `—` |
| `done_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "operation_id" → "bulk_operations.id"
- "vpn_account_id" → "vpn_accounts.id"

**Unique constraints**
- `"operation_id", "vpn_account_id", name="uq_bulk_items_operation_account"`

### `panel_events`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `panel_id` | `sa.Uuid()` | False | `—` |
| `dedup_key` | `sa.String(length=200)` | False | `—` |
| `event_id` | `sa.String(length=100)` | True | `—` |
| `action` | `sa.String(length=40)` | False | `—` |
| `username` | `sa.String(length=128)` | True | `—` |
| `enqueued_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `received_at` | `sa.DateTime(timezone=True)` | False | `—` |
| `status` | `sa.String(length=12)` | False | `—` |
| `available_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `attempts` | `sa.Integer()` | False | `—` |
| `processed_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `outcome` | `sa.String(length=200)` | True | `—` |
| `vpn_account_id` | `sa.Uuid()` | True | `—` |
| `payload` | `sa.JSON()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "panel_id" → "panels.id"
- "vpn_account_id" → "vpn_accounts.id"

**Unique constraints**
- `"panel_id", "dedup_key", name="uq_panel_events_dedup"`

### `payment_attempts`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `payment_id` | `sa.Uuid()` | False | `—` |
| `action` | `sa.String(length=30)` | False | `—` |
| `result` | `sa.String(length=30)` | False | `—` |
| `data` | `sa.JSON()` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "payment_id" → "payments.id"

### `refund_operations`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `payment_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `amount` | `sa.BigInteger()` | False | `—` |
| `currency` | `sa.String(length=8)` | False | `—` |
| `idempotency_key` | `sa.String(length=100)` | False | `—` |
| `external_ref` | `sa.String(length=200)` | True | `—` |
| `attempts` | `sa.Integer()` | False | `"0"` |
| `lease_owner` | `sa.String(length=64)` | True | `—` |
| `lease_expires_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `started_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `finished_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `last_error` | `sa.String(length=500)` | True | `—` |
| `requested_by` | `sa.Uuid()` | True | `—` |
| `reason` | `sa.String(length=500)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |
| `updated_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "payment_id" → "payments.id"
- "store_id" → "stores.id"

**Unique constraints**
- `"idempotency_key", name=op.f("uq_refund_operations_idempotency_key"`
- `"payment_id", name=op.f("uq_refund_operations_payment_id"`

### `payment_receipt_fingerprints`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `payment_id` | `sa.Uuid()` | False | `—` |
| `store_id` | `sa.Uuid()` | False | `—` |
| `file_unique_id` | `sa.String(length=128)` | True | `—` |
| `sha256` | `sa.String(length=64)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "payment_id" → "payments.id"
- "store_id" → "stores.id"

### `provisioning_attempts`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `order_id` | `sa.Uuid()` | False | `—` |
| `vpn_account_id` | `sa.Uuid()` | True | `—` |
| `attempt_no` | `sa.Integer()` | False | `—` |
| `action` | `sa.String(length=20)` | False | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `error_kind` | `sa.String(length=20)` | True | `—` |
| `error` | `sa.Text()` | True | `—` |
| `finished_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "order_id" → "orders.id"
- "vpn_account_id" → "vpn_accounts.id"

**Unique constraints**
- `"order_id", "attempt_no", name=op.f("uq_provisioning_attempts_order_id_attempt_no"`

### `reconciliation_issues`

| Column | SQLAlchemy type expression | Nullable | Default / server default |
|---|---|---:|---|
| `vpn_account_id` | `sa.Uuid()` | False | `—` |
| `kind` | `sa.String(length=40)` | False | `—` |
| `details` | `sa.JSON()` | True | `—` |
| `status` | `sa.String(length=20)` | False | `—` |
| `occurrences` | `sa.Integer()` | False | `"1"` |
| `last_seen_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `resolved_at` | `sa.DateTime(timezone=True)` | True | `—` |
| `resolution` | `sa.String(length=300)` | True | `—` |
| `id` | `sa.Uuid()` | False | `—` |
| `created_at` | `sa.DateTime(timezone=True)` | False | `sa.text("now()")` |

**Foreign keys**
- "vpn_account_id" → "vpn_accounts.id"

## Required follow-up verification

1. Compare this extracted inventory with SQLAlchemy `Base.metadata` and the generated Alembic upgrade SQL in CI.
2. Inspect PostgreSQL catalogs after applying the baseline in an ephemeral PostgreSQL instance; compare columns, constraints, indexes, sequences, triggers, and deferrability.
3. Extract ORM relationships separately: target, `back_populates`, cascade, `passive_deletes`, `uselist`, and loading strategy. A migration FK alone does not establish ORM ownership semantics.
4. Add a schema snapshot test that fails on unreviewed drift and a clean-database migration test that exercises the deferred balanced-ledger constraint.
5. Review every nullable/default choice against domain invariants before the clean-slate schema is frozen.
