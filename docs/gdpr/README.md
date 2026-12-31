# GDPR docs

Audience: DPO, auditor, regulator, you-in-6-months when someone
asks "where do we stand on Art. X?".

## By GDPR article

| Article | What it requires | File |
|---|---|---|
| **Art. 5** | Lawfulness, minimisation, accuracy, storage limit | [`data-inventory.md`](data-inventory.md), [`retention-policy.md`](retention-policy.md) |
| **Art. 6, 7** | Legal basis + withdrawal of consent | (implementation: `ConsentDocument` / `ConsentRecord` models, `apps/commissioning/services/consent_service.py`) |
| **Art. 13, 14** | Information given to data subjects (privacy policy) | *Privacy notice — maintained per tenant, outside this repository* |
| **Art. 15** | Right of access (SAR / data export) | (implementation: `apps/gdpr/views.py` → `/api/gdpr/my-data/`) |
| **Art. 17** | Right to erasure | [`deletion-roadmap.md`](deletion-roadmap.md) |
| **Art. 25** | Data protection by design + by default | (cross-cutting — see the internal auth reference and logging overview) |
| **Art. 28** | Sub-processor contracts (DPA / AVV) | [`avv-template.md`](avv-template.md) |
| **Art. 30** | Records of processing activities (VVT) | [`processing-activities.md`](processing-activities.md) |
| **Art. 32** | Security of processing | *Security documentation is maintained internally.* |
| **Art. 33, 34** | Breach notification (72h) | [`breach-runbook.md`](breach-runbook.md) |
| **Art. 35** | Data Protection Impact Assessment (DPIA) | [`dpia-assessment.md`](dpia-assessment.md) |
| **Art. 5(1)(e) + DSGVO §§ 257 HGB / 147 AO** | Retention | [`retention-policy.md`](retention-policy.md), as a picture with the backups: [`backups-and-retention.html`](backups-and-retention.html) (download it and open it in a browser) |

## Review cadence

| File | Next review |
|---|---|
| `data-inventory.md` | Annual (next: see header) |
| `retention-policy.md` | Annual |
| `backups-and-retention.html` | With every change to `retention-policy.md` or the backup schedule |
| `processing-activities.md` | Annual + on any vendor change |
| `breach-runbook.md` | Annual + after any drill |
| `dpia-assessment.md` | On any "high risk" scope change |
| `deletion-roadmap.md` | With every change to the erasure flow |
| `avv-template.md` | Annual (legal text + vendor list) |

## Linking rule

Documents in this directory are **public**. They may link only to other public
paths — committed docs in this directory, or source files under `jasmin-core/`.
Never link into `docs/code_audit/`, `docs/todos/` or `docs/security/`: those are
gitignored and resolve to nothing for anyone who clones the repository.
