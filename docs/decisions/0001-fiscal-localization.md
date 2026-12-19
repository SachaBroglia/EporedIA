# Separate user language from company tax rules

Status — Proposed for Phase 6

Each user chooses a display language. Each company has a fiscal profile.
Language, IP address and server location must never select tax rules.
Use the company profile, transaction details and applicable date.
Keep the rule version used for each posting.

## Acceptance checks for future implementation

1. Switch Italian to English. The same invoice keeps its tax codes and amounts.
2. Switch from an Italian to a Croatian company. Keep the user language and load the selected company profile.
3. Reopen a posted invoice after a rule update. Preserve the original calculation and rule version.
4. Omit a required cross-border detail. Ask for it and allow a draft only.
5. Ask the assistant about a rule with no verified source. Report the gap and request review.
6. Go offline. Allow drafts and flag any pending online checks.
