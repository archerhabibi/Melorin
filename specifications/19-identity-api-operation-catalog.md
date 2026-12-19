# 19. Identity API: operation-level route and behavior catalog

## Scope and evidence

This catalog extracts route decorators from the split Identity route modules on this branch. The route families are composed by `modules/identity/router.py`: `sign_in.auth` is mounted as the authentication family and `account.me` as the account family. The final global path also depends on the application mount prefix recorded in document 16. Paths below are therefore family-local unless explicitly stated; they must not be interpreted as a replacement for the generated FastAPI OpenAPI document.

## Route inventory

| Family | Method | Family-local path | Handler |
|---|---:|---|---|
| account | GET | `/` | `get_me` |
| account | PATCH | `/` | `update_me` |
| account | GET | `/stores` | `my_stores` |
| account | POST | `/link-codes/telegram` | `create_telegram_link_code` |
| account | POST | `/web-handoff` | `create_web_handoff` |
| account | POST | `/identities/google` | `attach_google` |
| account | POST | `/identities/email` | `attach_email` |
| account | POST | `/admin/password` | `change_admin_password` |
| account | POST | `/password` | `set_password` |
| account | POST | `/2fa/setup` | `totp_setup` |
| account | POST | `/2fa/enable` | `totp_enable` |
| sign_in | POST | `/email/request-code` | `email_request_code` |
| sign_in | POST | `/email/verify-code` | `email_verify_code` |
| sign_in | POST | `/password/login` | `password_login` |
| sign_in | GET | `/google/config` | `google_config` |
| sign_in | GET | `/google/nonce` | `google_nonce` |
| sign_in | POST | `/google` | `google_login` |
| sign_in | POST | `/telegram/webapp` | `telegram_webapp` |
| sign_in | POST | `/telegram/bot` | `telegram_bot_login` |
| sign_in | POST | `/telegram/link` | `telegram_link` |
| sign_in | POST | `/web-handoff/redeem` | `web_handoff_redeem` |
| sign_in | POST | `/refresh` | `refresh` |
| sign_in | POST | `/logout` | `logout` |
| admin_invite | POST | `/admin-invite/inspect` | `admin_invite_inspect` |
| admin_invite | POST | `/admin-invite/enroll` | `admin_invite_enroll` |
| admin_invite | POST | `/admin-invite/accept` | `admin_invite_accept` |
| google_redirect | GET | `/google/start` | `google_start` |
| google_redirect | GET | `/google/callback` | `google_callback` |
| google_redirect | GET | `/google/pending` | `google_pending` |
| google_redirect | POST | `/google/confirm` | `google_confirm` |
| google_redirect | POST | `/google/cancel` | `google_cancel` |

## Family responsibilities

### Authentication (`/auth`)

- Email one-time-code request and verification: `email_request_code`, `email_verify_code`.
- Password sign-in: `password_login`.
- Google configuration, nonce, token login, and redirect-based start/callback/pending/confirm/cancel flows.
- Telegram WebApp and bot sign-in, plus Telegram identity linking.
- Web hand-off creation/redeem, refresh, and logout.
- Admin invitation inspect/enroll/accept operations are registered onto the authentication router by importing `admin_invite`.
- Google redirect endpoints are registered onto the authentication router by importing `google_redirect`.

### Account (`/me`)

- Current account read/update and store membership listing.
- Telegram link-code and web-handoff creation.
- Attach Google/email identities; change admin password or set account password.
- TOTP setup and enablement. This inventory does not imply a complete disable/recovery/rotation lifecycle; those operations must be verified independently.

## Behavioral requirements derived from handlers

1. **Separate authentication from account management.** Sign-in endpoints must not require an already authenticated session unless the handler explicitly requires a prior challenge or state token; account endpoints must resolve the current authenticated principal.
2. **Challenge lifecycle.** Email codes, Google nonce/state, Telegram login payloads, admin invitation tokens, and web hand-off tokens must be single-purpose, short-lived, replay-resistant, and bound to the intended action and identity. The exact TTL, attempt limits, and storage semantics belong in the operation contract, not inferred from route names.
3. **Identity attachment is not person consolidation.** Attaching a Google or email credential to the current account must enforce uniqueness and explicit proof of control. It must not silently merge separate person/customer records.
4. **Session rotation.** Refresh and logout must define refresh-token rotation, reuse detection, cookie clearing, revocation scope, and behavior under concurrent refresh attempts.
5. **TOTP enrollment.** Setup must not activate TOTP before successful proof; enablement must be replay-protected and audited. Recovery-code semantics must be specified if supported.
6. **Admin invitation safety.** Inspect/enroll/accept must enforce invitation status, expiry, intended recipient, one-time consumption, and privilege assignment policy.
7. **Privacy.** Login and identity-attachment errors must avoid account enumeration; secrets, codes, raw tokens, and provider credentials must never be logged.
8. **Rate limiting.** Apply per-IP and per-identity limits to code requests, password attempts, Telegram/Google verification, invitation inspection, and link operations; return stable retry semantics without leaking whether an account exists.
9. **Auditability.** Record security-relevant identity attach/detach, password changes, TOTP activation, invitation acceptance, session revocation, and suspicious token reuse without persisting bearer secrets.

## Acceptance scenarios

- Replaying a consumed email code, Telegram login payload, invitation, or web-handoff token is rejected.
- A code requested for one normalized email cannot authenticate a different email.
- Concurrent refresh requests cannot create two independently valid successor refresh tokens.
- A Google identity already attached to another account cannot be attached to the current account.
- A failed TOTP proof leaves TOTP disabled.
- A rejected or expired invitation cannot grant an admin role.
- Repeated invalid attempts trigger throttling while preserving generic authentication error responses.
- Logout invalidates the intended session/token family and clears the browser cookie.

## Remaining extraction work

- Capture exact request/response Pydantic schemas, status codes, response headers, cookie attributes, and dependency trees for every operation.
- Resolve final router prefixes and `include_router` mount composition by importing the FastAPI app in a controlled environment and exporting `app.routes` plus `app.openapi()`.
- Extract exact TTLs, rate-limit policies, token storage/replay rules, and audit events from service implementations and tests.
- Verify all security scenarios against tests; route presence alone is not proof of enforcement.
