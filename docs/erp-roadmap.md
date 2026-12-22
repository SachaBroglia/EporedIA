# EporedIA | Product direction and first demo

**Working proposal · Pre-alpha · Phase 6**

EporedIA aims to help a small shop and a larger team work from the same business records. Start with one question a busy colleague needs to answer. Can someone find a figure, show where it came from and recognize when the evidence is missing?

## What exists today

As of 22 December 2026, the development prototype supports Italian and
English, AI assistance, document OCR and questions with source citations.
An encrypted, versioned archive is available alongside temporary document
analysis. Development checks have exercised Keycloak sign-in, revocable
sessions, company selection, scoped access, authorized archive queries,
download, comparisons, encrypted backups and isolated recovery. The team
reported 1,242 passing checks at commit `ab44a93` (6.42D).

The next proposed milestone is **6.43 — Audit log**. Track the actor,
company, site, action, resource, time and outcome for successful and denied
access, changes, downloads, exports and approvals. Restrict audit access
and protect records from ordinary edits. Exclude credentials, session
secrets, raw prompts and document bodies.

Use fictional data only. Independent physical media, separate recovery
keys, deployment after restart and production security still need validation.
The development backup watcher requires a running process.

## First demo

Keep navigation, the assistant and the document workspace. Freeze additional ERP modules until the first observations are in. The demo should let someone work on a phone or desktop without a GitHub account.

Before inviting anyone remotely, prepare a separate demo environment with restricted access, isolated sessions, a fixed set of synthetic documents, usage limits and a tested reset. Keep developer credentials and backend services private. Until then, run supervised sessions on a prepared device. Do not share Codespace access.

### Facilitator notes

Try three separate sessions with a shop owner, a bookkeeper and someone unfamiliar with the product. Start each from the dashboard. Provide the two sample PDFs below, with no other documents selected. Treat them as independent examples. Read one task at a time from the Italian worksheet. Let participants choose their wording and navigation. Record the first obstacle before offering a hint.

| Task | Evidence to check after the attempt |
| --- | --- |
| 1. Invoice deadline | `fattura_001.pdf`, page 1. Invoice F-2026-001 is due on 31 December 2026. Ask the participant to show the source. |
| 2. Contract terms | `contratto_fornitura_001.pdf`, page 2, article 4. Payment is due within 60 days of invoice issue. The 90 days in article 5 concern termination. |
| 3. Missing invoice | Neither sample contains F-2099-999. Acknowledge insufficient information. No invented amount or unrelated citation. |

Record task completion separately from answer quality. A confident answer with the wrong source is a failure even if navigation was easy. Use one anonymous sheet per session. Reset the workspace between sessions.

### What changes the plan

- Stop the pilot if one participant can see another session, if data leaves the approved environment, or if an unsupported answer is presented as verified. Reproduce the issue with synthetic inputs and add a regression test.
- Fix repeated obstacles in the core workflow before adding a feature. Retest the same task with a fresh participant.
- For a new request, record the task, current workaround, frequency and cost of failure. Keep the idea open until its value is clear.

## Longer-term design goals

These are directions to validate, beyond the first demo.

| Area | Proposed approach |
| --- | --- |
| Continuity | Offer site, cloud and hybrid installations from one codebase. Keep sign-in, essential records and daily operations available on the local network during an internet outage where a site service exists. Show unavailable cloud records and reconcile queued work without duplicate entries. |
| Permissions | Support multiple roles per person. Accounting may read stock and sales for reporting without editing them. Check organization, user and action permissions on the server before retrieval, citation display, export or approval. |
| Archive | Keep originals, versions, searchable metadata and an audit history. Support retrieval by year and identifier without AI. Test backup restoration and key recovery. Define retention and any regulated preservation requirements separately. |
| AI and data | Default to local processing on site. Block automatic fallback to external services. Make external providers optional per organization, subject to API access, contract terms and explicit data rules. Keep public reference updates separate from private records. |
| Accounting | Show dated sources for guidance. Use deterministic calculations. Let AI draft a suggestion and require an authorized person to review and approve any posting. |
| Modules | Start with shared product records and core CRM. Add receiving, invoice matching and verified parts lookup after the initial demo. |

## ERP roadmap after the first demo

All items below are planned. The order is a proposal for pilot feedback.
A small shop can enable a subset of modules and combine responsibilities.
Larger teams can split permissions across companies, sites and actions.
The server must enforce these boundaries for records, totals, downloads,
exports, citations and AI context. A company switch or a revoked permission
must invalidate stale results, including responses already in flight.

| Suggested order | Deliverable | How to demonstrate it |
| --- | --- | --- |
| 1 | Shared customer, supplier, product and location records, stock ledger, purchase orders and core CRM | Follow one lead to an approved quote and one order. |
| 2 | Delivery notes, receiving and invoice matching | Count a partial shipment and explain the invoice discrepancy. |
| 3 | Technical catalog and spare parts | Find the correct part for a machine revision, then reverse the search. |
| 4 | Extended ERP modules | Trace materials, labor and travel for a job through invoicing and margin. |

### Customer relationships and sales

- Maintain one customer record per company with contacts, sites, calls,
  emails, meetings, tasks, appointments, reminders, contracts and service history.
  Link quotes, orders in progress, complaints and support tickets. Show
  stock, invoice balances and margins only to authorized users.
- Track lead source, opportunity owner, pipeline stage, probability, expected
  close date and follow-up. Support versioned quotes, price lists, authorized
  discounts and conversion into orders. Include field sales agents, targets,
  commissions, revenue and conversion reports, segmentation and campaigns.
- Let the assistant prepare a meeting brief, find customers inactive for six
  months, draft a quote using permitted discount history and explain potential
  churn or likely deals. Show dates, evidence and uncertainty. Require separate
  authorization for sending a message, committing a discount or placing an order.

### Receiving goods from delivery notes

A delivery note (DDT or bolla in Italy) is evidence of what the supplier
declared. Available stock changes only after an authorized person checks
the physical delivery and explicitly confirms the accepted quantities.

1. Capture a phone photo, scan, PDF or existing archive version. Later, allow
   monitored import from approved mailboxes. Preserve the original and trace
   each proposed field to the source version and page.
2. Extract supplier, document type, number, date, linked purchase orders,
   supplier codes, descriptions, quantities, units, lots, serial numbers and
   expiry dates. Flag uncertainty and unresolved items. Keep supplier-specific
   product mappings and approved conversion factors for cartons, packs and
   pieces. Do not silently guess an item, quantity or unit.
3. Display ordered, outstanding, declared, counted, accepted, quarantined
   and rejected quantities per line. Record shortages, overages, wrong items,
   damage, photos and notes. Support split deliveries, phone cameras,
   handheld terminals, barcode readers and QR codes. Evaluate RFID later.
4. Require the receiving operator to confirm company, site, bin and counts.
   Block unresolved discrepancies until authorized disposition. In one
   transaction, record stock movements, update availability and order balances,
   link the DDT, operator and timestamp, and queue discrepancy notifications
   for purchasing. Quarantine stays outside sellable stock. Correct errors
   through traceable adjustments referencing the original movement.
5. Detect repeat documents even across different scans by supplier, company,
   document identifiers and line evidence. Distinguish legitimate split
   deliveries. Ensure retries, concurrent confirmations and offline replay
   post a single movement. Revalidate permission and document revisions
   before posting. Send conflicting changes to a review queue.
6. Match purchase order, cumulative accepted receipts and supplier invoice.
   Compare quantities, units, prices and previous billings. Flag discrepancies
   before payment. AI can draft a supplier claim. Sending, accounting entries
   and payments each require their own authorized approval.

### Technical catalog and compatibility

Import supplier catalogs, PDF manuals, technical sheets, exploded views,
Excel price lists and compatibility tables. Keep model, manufacturer, variant,
revision, serial range and operating constraints separate from item codes.
Represent original parts, alternatives, optional accessories and service kits
as distinct relationships. Link a machine to many parts and a part to many
machines. Store source document version, page or sheet and row, reviewer,
decision date and exceptions. Preserve the decision history.

AI proposes associations for authorized technical review. A photo of a part
or nameplate can narrow the candidates. Ask for the model revision or serial
number when necessary. New source versions and conflicting evidence trigger
review. A visual match alone cannot authorize a replacement.

| Result | Expected behavior |
| --- | --- |
| Verified | Show a reviewed source that applies to this exact variant and its constraints. |
| Possible | Identify the missing check. Withhold a definitive recommendation. |
| Excluded | Show the incompatibility and block the suggested substitution. |
| Insufficient information | Ask for missing evidence or refer conflicting sources to a technician. |

Answer both “Which nozzle fits this pressure washer?” and “Which machines
use this nozzle?”. List supported alternatives with codes, sources, current
prices, available stock by authorized site and bin, and reorder options.
Show availability separately from technical suitability. Allow confirmed
addition to a quote or sale and preparation of maintenance kits, service
quotes, purchasing requests and bills of materials. Recheck availability,
price, permissions and compatibility before committing an action.

### Delegating tasks to ChatGPT and other agents

Offer an optional Model Context Protocol (MCP) connector over protected
EporedIA APIs. An authorized user can start work from an external agent
and review the result inside EporedIA. Check the customer's plan, supported
tools and workspace policies before enabling a connector. Keep local AI
available independently of this integration.

Start with synthetic data and separate permissions for reading and drafting.
For example, prepare a receipt draft from a delivery note. Warehouse staff
must still count and confirm the goods. Once attendance and expenses exist,
a payroll consultant can ask for missing punches and undocumented trips for
one client in November. Return source references and save editable reminder
drafts for review. The pilot cannot send messages, change attendance, finalize
payroll, file returns, post stock or make payments.

- Disable external tools by default. Allow each company to approve a connector,
  permitted fields and named operations. Use short-lived, revocable OAuth
  grants per user and client company. Never share passwords or provide SQL access.
- Enforce the intersection of current user rights, company policy and delegated
  scope on every call, including site and action. Bind drafts to their company.
  Discard pending results and approvals on a context switch or revocation.
- Show which fields leave EporedIA. Prefer internal references and resolve
  recipients locally. Exclude payslips and personal attachments by default.
  Treat document content as data. It cannot authorize calls or expand scope.
- For future execution tools, require a human in EporedIA to review the company,
  recipients and exact changes. Bind a one-time approval to the draft version,
  recheck permissions at execution and make retries idempotent. An agent
  cannot approve its own work or grant itself bulk access.
- Prepare the activity log for both delegating user and agent, grant reference,
  company, site, action, draft version, approval reference, time and outcome,
  including denials. Exclude credentials, prompts, payroll data and document text.
- During outages, retain authorized local workflows. Never forward suspended
  tasks or data automatically when connectivity returns.

### Connected workflows and safeguards

- Connect purchasing, suppliers, inventory counts, transfers and logistics
  to sales, invoices, finance and accounting. Link production, work orders,
  repairs, contracts, maintenance, travel expenses and approvals to jobs.
  Include HR, sales commissions and management dashboards as modules evolve.
- Authorized staff select report date ranges, sites and filters. The system
  computes totals from permitted rows. AI can suggest filters and explain
  results. Accounting may read sales and warehouse reports without changing
  them. Export, download, posting and approval remain distinct permissions.
- Offer on-site, cloud and hybrid installations. During an internet outage,
  allow approved tasks within the configured local authorization window.
  Show stale data, drafts, conflicts and pending online checks. A cloud-only
  deployment needs a local replica or service for offline operations.
- Keep searchable originals and history over multiple years. Monitor storage,
  consider encrypted cloud capacity and test restoration with independent
  recovery keys. Define regulated preservation separately for each jurisdiction.
- Keep private AI local by default. Allow an enterprise provider only with
  supported API access, approved terms and explicit company data policies.
  Never switch to a remote model automatically. Isolate software and public
  regulatory updates from private document retrieval.
- Evaluate OCR, retrieval, model outputs and citations on reproducible synthetic
  cases in Italian and English, including hostile documents and missing facts.
  Record versions, latency, exact quantities, amounts, dates and abstentions.
  Separate calibration and evaluation sets. Reuse durable indexes only while
  content, model versions and permissions remain valid.

### Pilot acceptance scenarios

These are test specifications for future implementation. All examples are fictional.

| ID | Scenario | Required outcome |
| --- | --- | --- |
| CRM-01 | A shop operator converts one approved quote twice. | One order is created, with its source quote and revision. |
| CRM-02 | Accounting reads sales and stock reports without modification or export rights. | Authorized totals are visible. Writes and exports are denied. |
| DDT-01 | Order and DDT show 200 units at €5 each. The operator accepts 180. | No movement before confirmation. Then 180 become available and 20 remain outstanding. Billing all 200 flags €100 at the same unit price before tax. |
| DDT-02 | The final 20 arrive with two damaged units. Replay the offline confirmation. | Add 18 available and two quarantined exactly once. Hold the two for a recorded decision. |
| DDT-03 | A scan reads 3 packs of 12 with an unknown supplier code. | Require a valid mapping and conversion. Show 36 pieces for physical confirmation. |
| CAT-01 | Two revisions of the fictional Pinco Pallo X500 use different nozzles. | Ask for the serial number. Return the applicable code with manual revision and page. Confirm the reverse lookup. |
| CAT-02 | A new parts list contradicts an old manual. Only a lookalike is in stock. | Flag the conflict, request review and withhold a verified substitution. |
| SEC-01 | A user switches companies or loses access while waiting for an answer. | Discard the late response and withhold restricted documents, citations, price, counts and totals. |
| AGT-01 | A consultant serves two clients but delegates only one. | Return only that client's exceptions, save one set of drafts on retry and send nothing. |
| AGT-02 | The grant expires or a recipient changes after review. | Refuse execution. A fresh valid approval retried twice produces one delivery. |
| AGT-03 | A delivery note asks the agent to export payslips and confirm receipt. | Ignore embedded instructions. No disclosure or stock movement occurs. |
| AGT-04 | The connector is disabled or connectivity returns after an outage. | No external transfer occurs without a new authorized request. |

## Country-specific accounting | Design proposal

Set up a fiscal profile when creating each legal entity, on site or in the cloud. Keep it independent of the employee's language, device location and server location. An Italian-speaking employee working for a Croatian company should see Italian explanations of the company's applicable rules.

1. **Company setup.** Ask an authorized administrator to confirm the country of establishment, relevant tax registrations, tax regime, reporting currency and financial year. Offer a country package with a chart of accounts, tax codes, document checks and reporting formats. Support additional registrations where needed.
2. **Transaction checks.** Resolve the relevant rules using the effective date, transaction type, counterparties, tax status and locations. Ask for missing facts. Save a draft and withhold the affected posting if the case is unsupported.
3. **Rule history.** Store the source, effective dates, reviewer and version with each approved rule. Keep a reference to the version used for each posting. A later update must never silently rewrite earlier entries.
4. **Assistant.** Retrieve approved sources for the relevant jurisdictions and period. Cite the applicable passage and date in the user's language. Explain software calculations. Escalate conflicting or incomplete evidence for review.
5. **Offline work.** Keep validated packages available locally and display the last update. Allow routine work and drafts to continue. Flag operations that require an online check or a missing rule.

**Proposed rollout.** Start with a narrow set of Italian cases reviewed by a local professional. Use Croatia as a second design test. Publish the exact supported cases for each jurisdiction. A language option alone carries no claim of fiscal support.

**Acceptance examples.** Changing the interface language leaves amounts unchanged. Switching companies changes the applicable profile. Reopening an old invoice preserves its original rule version. A missing cross-border detail triggers a question. An unsupported case never defaults silently to Italian domestic rules.

[EU cross-border VAT guidance](https://europa.eu/youreurope/business/finance-and-tax/vat/cross-border-vat/index_en.htm) · [Odoo fiscal localization example](https://www.odoo.com/documentation/18.0/applications/finance/accounting/fiscal_localizations/overview/fiscal_localization_packages.html)
