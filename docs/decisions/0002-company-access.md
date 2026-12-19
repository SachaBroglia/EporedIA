# 0002 — Companies, sites and access control

**Phase 6.34 · Proposed · Design only**

A person signs in once and works in one company at a time. A company can
have several sites. A person can hold different roles in each company
and at each site. A small shop can start with one company and one site.

The current prototype does not enforce this design. Use fictional data
until authentication and isolation have been implemented and verified.

## Decision

Use the legal entity as the boundary for business data. A site belongs
to exactly one company. An accountant serving two companies needs two
separate memberships. Changing language keeps the current company and
permissions. Changing company selects its own fiscal profile as described
in [decision 0001](0001-fiscal-localization.md).

### Example access matrix

| Person | Company | Scope | Allowed | No grant for |
| --- | --- | --- | --- | --- |
| Marta, accounting | A | All sites | Prepare accounting drafts, read sales and stock reports | Change stock, edit orders, export sales |
| Marta, stock operator | A | Ivrea only | Record stock movements | Record movements at other sites |
| Luca, shop owner | B | Single shop | Prepare accounting drafts, manage orders and record stock movements | Approve payments or manage access by default |
| Marta, external reviewer | B | Company | Read selected accounting reports | Edit entries or read the shop's inventory |

Role names are starting templates. Administrators assign specific actions.
Add a reporting role without granting access to underlying payroll, bank
details or unrelated attachments. Grant export and approval separately.
Account administration alone gives no business data access. Prevent users
from granting themselves privileges. Keep initial administrator enrollment
separate from ordinary invitations.

## Proposed PostgreSQL model

| Table | Key fields and constraints |
| --- | --- |
| users | Personal identity, language and active status. Link sign-in identities by verified issuer and subject. |
| companies | Company ID, name, status and fiscal profile reference. |
| sites | Company ID and site ID form a unique pair. |
| memberships | Unique company and user pair, status and access revision. |
| roles | Company ID, role ID and name. |
| permissions | Stable action codes such as inventory.read, inventory.move and sales.export. |
| role_permissions | Connect a company role to an action code. |
| role_assignments | Connect a membership and role in the same company. Require either explicit company scope or a site in that company. |
| sessions | User, active company, expiry, revocation and access revision. Store only a digest of the session secret. |
| audit_events | Actor, company, site if applicable, action, resource ID, outcome, timestamp and request ID. |

Every business row carries a non-null company ID. Use composite foreign
keys for related sites, roles, memberships and documents so that a record
cannot point across companies. A company-wide record requires an explicit
company-wide grant. A missing site on a site-specific record is an error.

## How a request is decided

1. FastAPI verifies the session, active user, company and active membership.
   Treat a company selected in the browser as a request to switch. Verify
   membership before issuing a new session context.
2. Resolve the resource in that company. Check action and scope together
   on the **same assignment**. A company-wide read grant and a site-specific
   write grant must never combine into company-wide write access.
3. Enforce workflow restrictions even if a role grants the action. For
   example, a two-person approval policy blocks approving one's own draft.
   Keep approvals disabled until the company defines its approval policy.
4. Deny when context, scope or permission is missing. Apply the same checks
   to reports, exports, attachment downloads and background jobs. Filter
   rows and permitted fields before calculating totals or generating files.
5. Apply PostgreSQL row-level security as a second company boundary. Set
   verified context inside each transaction. Deny missing context for reads
   and writes. Run requests under a non-owner role without superuser or
   BYPASSRLS privileges. Use a separate migration role.

On company switch, clear drafts from the screen, selected uploads, answers
and citations. Ignore late responses from the previous context. Recheck
authorization when a queued job runs and when a result is delivered.

## Sign-in and continuity

- Use individual accounts and a maintained identity provider. Require
  multifactor authentication for privileged users and recent authentication
  for role changes. Rate-limit sign-in and recovery attempts.
- Use HTTPS and revocable server sessions with Secure, HttpOnly and SameSite
  cookies. Protect state-changing requests against CSRF. Rotate sessions
  after login and privilege changes. Enforce idle and absolute expiry.
- A membership change invalidates prior access for that company. Verify
  the current revision on every request. Keep other memberships independent.
- For site installations, keep the identity service, permissions and core
  records reachable on the LAN. An internet outage can delay remote revocation.
  Allow only preapproved local work within a bounded offline window. Block
  role changes, exports and approvals while disconnected. After expiry
  require revalidation. A cloud-only installation needs connectivity.
- On reconnect, reconcile pending operations by unique ID, recheck permissions
  and send conflicts to review. Never silently duplicate an operation.

## Documents and AI

Authorize the user before searching. Restrict results by company, site and
document permissions before any text enters a model prompt. Check the same
rights for snippets, citations and downloads. Restrict cached answers to the
same user, company and permission revision. Clear them on access changes.

Keep external AI disabled by default. Local model unavailability must never
trigger external transmission. Record access decisions without logging
document text, raw prompts, credentials or session secrets. Keep audit
records separate from ordinary business edits and restrict audit access.

## Acceptance checks for future implementation

| ID | Scenario | Expected result |
| --- | --- | --- |
| A01 | Marta reads company A stock reports for Ivrea and Turin | Both are visible |
| A02 | Marta records a stock movement in Ivrea, then Turin | Allow Ivrea only |
| A03 | Marta reads a sales report and tries to export it | Allow reading only |
| A04 | Luca combines three roles at the shop | Allow the three assigned workflows, deny access administration |
| A05 | Marta switches from A to B while an A answer is pending | Show only B rights and discard the late answer |
| A06 | A user requests another company's document by ID or through AI | No content, filename, citation or model input from that document |
| A07 | An administrator suspends Marta in A | Deny the next online request in A and retain B membership |
| A08 | A pooled connection is reused without company context | No business rows returned or written |
| A09 | An operator submits a movement with another company's site | Reject before commit and enforce the database constraint |
| A10 | Internet fails at a configured site | Approved local work continues within the window, sensitive actions wait |
| A11 | Connectivity returns and the same operation arrives twice | Apply once or send to review |
| A12 | A report excludes restricted documents | Totals, AI summaries and exports exclude those records too |

## Next implementation decision

Start with two fictional companies, two sites in A and one in B. Implement
membership and scoped authorization tests before connecting business data.
Choose the identity provider, offline window, recovery procedure and
approval policy before enabling the corresponding features.

## Engineering references

- [OWASP authorization guidance](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)
- [OWASP multi-tenant security guidance](https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html)
- [OWASP authentication guidance](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)
- [PostgreSQL row security policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)
