# Accounts & Access Email Automation

[![CI](https://github.com/jagruthp-nd/Accounts-Access-Automation-Email/actions/workflows/ci.yml/badge.svg)](https://github.com/jagruthp-nd/Accounts-Access-Automation-Email/actions/workflows/ci.yml)
[![CodeQL](https://github.com/jagruthp-nd/Accounts-Access-Automation-Email/actions/workflows/codeql.yml/badge.svg)](https://github.com/jagruthp-nd/Accounts-Access-Automation-Email/actions/workflows/codeql.yml)
[![Python 3.11](https://img.shields.io/badge/python-3.11-blue.svg)](https://www.python.org/)
[![Azure Functions](https://img.shields.io/badge/Azure-Functions-0078D4.svg)](https://azure.microsoft.com/en-us/products/functions)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

> **Azure Function App:** `accounts-access-email-automation` · **Resource Group:** `ITinfra_automations` · **Region:** Central India · **Plan:** Flex Consumption (Linux, Python 3.11)

An Azure Functions app that automatically emails every new Netradyne employee, on their second day, a personalized list of the accounts and tools provisioned for their specific team — with an IT-controlled sign-off gate, multi-region scheduling, and a full audit trail. Built as the "Day 2" half of a two-stage onboarding pipeline (Day 1 issues the welcome email + first-login credentials; this repo handles the Day 2 accounts & access follow-up).

---

## 🧩 Challenge → Solution → Impact

### Challenge

New-hire onboarding at a multi-region company (US, UK, India) has a hard sequencing problem: an employee's Day 1 welcome email can go out on a timer, but the **Day 2 "here's everything you have access to" email cannot** — it depends on a human (an L1 IT Engineer) finishing manual account provisioning first, and that provisioning finishes at unpredictable times. On top of that:

- Every division (Sales, Cloud, Device, Analytics, Finance, HR, …) needs a **different list of applications** in that email — hand-crafting each one doesn't scale past a handful of hires.
- IT Engineers have **no access to run scripts or Azure Functions** — whatever "I'm done, send the email" signal exists has to live somewhere they *can* touch, like a directory attribute.
- A naive "run once a day" timer risks **double-sending** if the engineer finishes provisioning after the timer already ran, or **silently sending nothing** if a permissions/config problem returns empty data instead of an error.
- Three regions means three timezones, three sets of business hours, and three HR/IT distribution lists to route CCs to correctly.

### Solution

A set of Azure Functions, timer- and HTTP-triggered, built around one core idea: **use an Azure AD Custom Security Attribute as the hand-off signal between a human and the automation.**

- **`Onboarding.AccessProvisioned`** is the gate. Day 1 sets it to `"No"`. The L1 Engineer flips it to `"Yes"` in the Entra ID portal — no scripting knowledge required, just one directory role (`Attribute Assignment Administrator`). The Day 2 function only emails users where this is `"Yes"`, and writes back `"Day2EmailSent"` on success as a **deduplication lock**, so a user is never emailed twice no matter how many times the timer fires.
- **Twice-daily runs per region** (morning + afternoon) act as a safety net — the afternoon run catches anyone provisioned after the morning pass, without ever re-sending to someone the morning run already handled.
- **Keyword-based department detection** (`detect_department`) maps 63+ real-world sub-department strings to 9 divisions, each with its own curated application list in `department_access_config.json` — adding a new sub-department is a config/lookup-table change, not a code change to the email logic.
- **Fail-safe, not fail-silent.** Microsoft Graph can return the custom attribute as `null` with an HTTP 200 (no error) when the service principal is missing a specific directory role. The automation detects this exact "0 emails sent, no error thrown" fingerprint and proactively **alerts admins by email** instead of exiting quietly — the kind of edge case that turns into a multi-day silent outage if left unhandled.
- **Warm-up timers** fire 15 minutes before each real run to counter cold starts on the Flex Consumption plan, so the on-time trigger never eats a cold-start penalty.
- **Audit logging** (Azure Blob in production, local JSON for testing) records every send/skip/failure with a timestamp, so Day 2 can verify Day 1 actually succeeded before it emails anyone, and so IT has a queryable trail for compliance questions.
- **HTTP manual-trigger functions** let IT re-send to a specific user (bypassing the gate) or re-run the batch on demand — no redeploy needed to fix a one-off miss.

### Impact

- **Removes a fully manual, easy-to-forget step** from onboarding across three regions and two runs a day, without removing the human checkpoint (access provisioning) that has to stay manual for security reasons.
- **Zero duplicate or missed emails by design** — the attribute write-back lock and the two-run safety net together guarantee "sent exactly once, eventually," instead of relying on someone remembering to check.
- **Scales to any org structure** — new hires in any of 9 divisions (63+ sub-departments) automatically get the right application list with zero per-hire manual email drafting.
- **Converts a class of silent failure into an actionable alert** — the missing-permission / null-attribute edge case that would otherwise look like "everything's fine, 0 emails today" now pages IT directly with the root cause and the fix.
- **Self-service recovery for IT** — a failed or skipped send can be manually re-triggered via an HTTP endpoint in seconds, instead of needing a code change or redeploy.

---

## Table of Contents

1. [How It Works](#how-it-works)
2. [Project Structure](#project-structure)
3. [Function Schedule](#function-schedule)
4. [End-to-End Workflow](#end-to-end-workflow)
5. [Department & Division Mapping](#department--division-mapping)
6. [Custom Security Attribute Gate](#custom-security-attribute-gate)
7. [L1 Engineer Role Setup](#l1-engineer-role-setup)
8. [Environment Variables](#environment-variables)
9. [Graph API Permissions](#graph-api-permissions)
10. [Manual Trigger](#manual-trigger)
11. [Local Testing](#local-testing)
12. [CI/CD & Code Quality](#cicd--code-quality)
13. [Deployment](#deployment)
14. [Security Notes](#security-notes)

---

## How It Works

Each regional timer function runs **twice a day** — at **7:00 AM** and **4:00 PM local time** (DOJ + 1). On each run it:

1. Queries Azure AD for all users whose `employeeHireDate` was **yesterday** in that region.
2. For each candidate, reads the `Onboarding.AccessProvisioned` Custom Security Attribute.
3. If the value is `"Yes"` (set by the L1 IT Engineer), it:
   - Detects the employee's division from their Azure AD `department` field.
   - Renders a division-specific HTML email listing all provisioned applications.
   - Sends the email via Graph API.
   - Sets `AccessProvisioned = "Day2EmailSent"` to prevent duplicate sends.
4. If the value is anything else (`"No"`, absent), the user is skipped and logged — no email is sent.

### Why two runs per day?

The morning run (7:00 AM) catches users whose access was provisioned and attribute set by end of DOJ. The afternoon run (4:00 PM) is a safety net — it catches:
- Users where the morning run was missed (e.g. cold start / transient failure), **or**
- Users where the L1 Engineer set `AccessProvisioned = "Yes"` during the DOJ+1 morning.

Because a successful send writes back `"Day2EmailSent"`, the afternoon run never re-sends to anyone the morning already handled. **The email is sent at most once per user.**

---

## Project Structure

```
Accounts & Access Email Automation/
│
├── Day2Email_US/             # Daily 7:00 AM & 4:00 PM PT
│   ├── __init__.py
│   └── function.json
│
├── Day2Email_India/          # Daily 7:00 AM & 4:00 PM IST
│   ├── __init__.py
│   └── function.json
│
├── Day2Email_UK/             # Daily 7:00 AM & 4:00 PM GMT
│   ├── __init__.py
│   └── function.json
│
├── WarmUp_US/                # Fires 15 min before each Day2 run — keeps host warm
│   ├── __init__.py
│   └── function.json
│
├── WarmUp_India/             # Fires 15 min before each Day2 run
│   ├── __init__.py
│   └── function.json
│
├── WarmUp_UK/                # Fires 15 min before each Day2 run
│   ├── __init__.py
│   └── function.json
│
├── ManualTrigger_Day2/       # HTTP trigger — on-demand send / testing
│   ├── __init__.py
│   └── function.json
│
├── tap_automation.py         # Core logic: GraphAPIClient, department detection, email helpers
├── email_template_day2.html  # HTML email template with division-specific placeholders
├── department_access_config.json  # Application list per division
│
├── host.json                 # Azure Functions host configuration
├── requirements.txt          # Python dependencies (pinned, CVE-audited)
├── requirements-dev.txt      # Lint/test/security tooling for local dev & CI
├── config.example.json       # Template for local config.json (never commit config.json)
│
├── tests/                    # Offline unit tests (no network / Azure calls) — see CI section
│   ├── test_department_mapping.py
│   ├── test_config.py
│   └── test_audit_logger.py
│
├── test_day2_email.py        # Local *live* test — sends a real Day 2 email to a test user
├── test_day1_day2_flow.py    # Local *live* test — simulates full Day 1 → Day 2 attribute flow
│
├── .github/workflows/        # CI (lint, tests, security scans) + CodeQL
├── deploy-app-settings.sh    # One-shot script to push all App Settings to Azure
├── .funcignore                # Files excluded from func publish
│
├── DEPARTMENT_MAPPING.md     # Full sub-department → division mapping table
└── SUBDEPARTMENT_QUICK_REFERENCE.md  # Quick lookup for all 63 sub-departments
```

---

## Function Schedule

| Function | Cron (UTC) | Local Time | Region |
|---|---|---|---|
| `WarmUp_US` | `0 45 14,23 * * *` | 6:45 AM & 3:45 PM PT | United States |
| `Day2Email_US` | `0 0 0,15 * * *` | 7:00 AM & 4:00 PM PT | United States |
| `WarmUp_India` | `0 15 1,10 * * *` | 6:45 AM & 3:45 PM IST | India |
| `Day2Email_India` | `0 30 1,10 * * *` | 7:00 AM & 4:00 PM IST | India |
| `WarmUp_UK` | `0 45 6,15 * * *` | 6:45 AM & 3:45 PM GMT | United Kingdom |
| `Day2Email_UK` | `0 0 7,16 * * *` | 7:00 AM & 4:00 PM GMT | United Kingdom |

> **Two runs per day:** The morning run sends emails for users provisioned by end of DOJ; the afternoon run is a safety net for users provisioned during the DOJ+1 morning or missed by the morning run. The `"Day2EmailSent"` write-back guarantees no duplicate sends.

> **Why warmup functions?** On the Flex Consumption plan, idle instances are deallocated. Each warmup timer fires 15 minutes before its matching Day 2 run to ensure the host is already running, preventing cold-start failures on the critical triggers.

---

## End-to-End Workflow

```
DOJ (Day 1)
──────────────────────────────────────────────────────────
  07:00 AM  Day 1 TimerTrigger fires
              └──► Sends welcome email + TAP to new joiner
              └──► Sets AccessProvisioned = "No"  ◄── automated

  (During the day / DOJ+1 morning)
  IT L1 Engineer provisions all default app access
              └──► Opens Entra ID → User Profile → Custom Attributes
              └──► Sets AccessProvisioned: No → Yes  ◄── manual

DOJ + 1 (Day 2)
──────────────────────────────────────────────────────────
  06:45 AM  WarmUp timer fires  (host stays warm)

  07:00 AM  Day2Email TimerTrigger fires (morning run)
              └──► Reads AccessProvisioned
                      ├── "Yes"            → Send email, set "Day2EmailSent"
                      ├── "Day2EmailSent"  → Skip (already sent)
                      └── "No" / other     → Skip, log, retry in afternoon run

  03:45 PM  WarmUp timer fires  (host stays warm)

  04:00 PM  Day2Email TimerTrigger fires (afternoon safety-net run)
              └──► Reads AccessProvisioned
                      ├── "Yes"            → Send email, set "Day2EmailSent"
                      │                      (morning was missed OR set this morning)
                      ├── "Day2EmailSent"  → Skip (already sent in the morning)
                      └── "No" / other     → Skip, log
```

---

## Department & Division Mapping

The automation maps an employee's Azure AD `department` field to one of **9 divisions**. Each division has its own application list in `department_access_config.json`.

| Division | Icon | Example Sub-Departments |
|---|---|---|
| Cloud | ☁️ | Cloud Engg Operations, Tech Account Mgmt, Product & SAAS, Product Management, IT, Infosec |
| Device | 💻 | Hardware, Software, QA, TPM, SCM, Device Product Success |
| Analytics | 📊 | Analytics 1–6 |
| Customer Support | 🎧 | CSM, Technical Support, CS Operations, CS-International, Enterprise Implementation |
| Sales | 💼 | Direct Sales, SDR, MM, EE, Channel Support, Solutions Engineers, Account Manager |
| Marketing | 📢 | Growth Marketing, Corporate Marketing, Product Marketing |
| Finance | 💰 | FP&A, Controllership, Finance Transformation |
| HR | 👥 | HR, HRBP, HR Ops, Talent Acquisition, Comp and Ben, Learning & TM, Admin |
| Default | 🏢 | Legal, Rev Ops, Biz Ops, BSG, and any unmatched department |

See [DEPARTMENT_MAPPING.md](DEPARTMENT_MAPPING.md) for the full mapping of all 63 sub-departments and [SUBDEPARTMENT_QUICK_REFERENCE.md](SUBDEPARTMENT_QUICK_REFERENCE.md) for a quick-lookup table.

---

## Custom Security Attribute Gate

### Attribute Details

| Property | Value |
|---|---|
| **Attribute Set** | `Onboarding` |
| **Attribute Name** | `AccessProvisioned` |
| **Type** | String (predefined values) |

### Value Lifecycle

| Value | Who Sets It | When |
|---|---|---|
| *(not present)* | — | Before Day 1 runs |
| `"No"` | Day 1 automation | Immediately after welcome email is sent |
| `"Yes"` | L1 IT Engineer | After all default access has been provisioned |
| `"Day2EmailSent"` | Day 2 automation | After Accounts & Access email is delivered |

### Why this design?

- **L1 Engineers have no access to Azure Functions** — they cannot trigger the automation directly.
- **Setting an attribute in Entra ID is within L1 scope** — with the `Attribute Assignment Administrator` role (see below).
- The attribute value `"Day2EmailSent"` acts as a deduplication lock — the daily timer will never send a second email to the same user.

---

## L1 Engineer Role Setup

L1 IT Engineers need **exactly one** Azure AD role to set this attribute. No other elevated permissions are required.

### Role to Assign

```
Azure AD Role: Attribute Assignment Administrator
```

### Steps (Azure Portal)

1. Sign in to [https://entra.microsoft.com](https://entra.microsoft.com)
2. Go to **Roles and administrators**
3. Search for **Attribute Assignment Administrator**
4. Click **+ Add assignments** → select the L1 Engineer accounts
5. Save

### How L1 Engineers Set the Attribute

1. Sign in to [https://entra.microsoft.com](https://entra.microsoft.com)
2. Navigate to **Users** → search for the new joiner
3. Open the user → **Properties** tab
4. Click **Edit** → scroll to **Custom security attributes**
5. Under the **Onboarding** attribute set, find `AccessProvisioned`
6. Change the value from `No` → `Yes`
7. Click **Save**

> For the full step-by-step guide with screenshots, see [docs/L1_ENGINEER_GUIDE.md](docs/L1_ENGINEER_GUIDE.md).

---

## Environment Variables

Set these in **Azure Portal → Function App → Configuration → Application Settings**, or run `deploy-app-settings.sh`.

| Variable | Required | Description |
|---|---|---|
| `TENANT_ID` | ✅ | Azure AD tenant ID |
| `CLIENT_ID` | ✅ | App Registration client ID |
| `CLIENT_SECRET` | ✅ | App Registration client secret |
| `SENDER_EMAIL` | ✅ | From address (`it-automation-service@netradyne.com`) |
| `ADMIN_EMAIL` | ✅ | Comma-separated admin emails for failure notifications |
| `COMPANY_NAME` | ❌ | Company name (default: `Netradyne`) |
| `EMAIL_SUBJECT_DAY2` | ❌ | Override the Day 2 email subject |
| `CSA_ATTRIBUTE_SET` | ❌ | Custom Security Attribute set name (default: `Onboarding`) |
| `CSA_ATTRIBUTE_NAME` | ❌ | Custom Security Attribute name (default: `AccessProvisioned`) |
| `RECENT_ACCOUNTS_DAYS` | ❌ | Look-back window for account creation filter (default: `30`) |
| `IT_TEAM_EMAIL` | ❌ | CC the IT team on every Day 2 email |
| `IND_HR` | ❌ | CC India HR on India Day 2 emails |
| `US_HR` | ❌ | CC US HR on US Day 2 emails |
| `UK_HR` | ❌ | CC UK HR on UK Day 2 emails |

---

## Graph API Permissions

The App Registration (`CLIENT_ID`) needs the following **Application** permissions with admin consent:

| Permission | Purpose |
|---|---|
| `User.Read.All` | Read employee profiles, hire dates, and department fields |
| `Mail.Send` | Send emails via `it-automation-service@netradyne.com` |
| `CustomSecAttributeAssignment.ReadWrite.All` | Read `AccessProvisioned = "Yes"` and write back `"Day2EmailSent"` |

---

## Manual Trigger

The `ManualTrigger_Day2` HTTP function allows sending the Day 2 email on demand without waiting for the daily timer. This is useful when:
- You want to test a specific user.
- An L2 Engineer needs to resend an email that previously failed.

### Endpoint

```
https://accounts-access-email-automation.azurewebsites.net/api/manualtrigger_day2
```

Get the function key from: **Azure Portal → accounts-access-email-automation → Functions → ManualTrigger_Day2 → Function Keys → default**

### Send to a specific user (CSA gate bypassed)

```
GET .../api/manualtrigger_day2?code=<key>&user=john.doe@netradyne.com
```

The CSA attribute is **not checked** in single-user mode — the email is sent regardless. Useful for users who skipped Day 1 or need a resend.

### Batch mode (CSA gate enforced)

```
GET .../api/manualtrigger_day2?code=<key>
```

Scans all yesterday's joiners and sends only to those with `AccessProvisioned = "Yes"`.

---

## Local Testing

```bash
# 1. Open the project
cd "Accounts & Access Email Automation"

# 2. Create virtual environment
python3 -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3. Copy and fill in credentials
cp config.example.json config.json
# Edit config.json — fill tenant_id, client_id, client_secret
# Set sender_email to a mailbox in your tenant that has Exchange Online

# 4. Send a Day 2 test email to a specific user (live — hits real Graph API)
python3 test_day2_email.py

# 5. Simulate the full Day 1 → Day 2 attribute flow (no email sent)
python3 test_day1_day2_flow.py
```

> ⚠️ **Never commit `config.json`** — it contains tenant credentials and is excluded by `.gitignore`.

**Sandbox testing:** The `_sandbox` block in `config.json` holds sandbox credentials for future tests. Swap them into the top-level fields before running, then swap back.

### Offline unit tests (no Azure credentials needed)

The `tests/` directory holds fast, fully offline unit tests for the pure logic (department detection, config loading, audit-log read/write) — these are what CI runs on every push:

```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest -v
```

---

## CI/CD & Code Quality

Every push and pull request to `main` runs through [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

| Job | What it checks |
|---|---|
| **Lint & Format** | `flake8` (style/error checks), `black --check` (formatting), `isort --check` (import order) |
| **Unit Tests** | `pytest` across Python 3.9 & 3.11, with coverage reporting — no live Azure/Graph calls |
| **Security & Dependency Scan** | `bandit` (static security analysis), `pip-audit` (known CVEs in dependencies), `gitleaks` (secret scanning) |
| **Validate Config** | Confirms `config.json` was never committed, every `*.json` file parses, every `function.json` has valid `scriptFile`/`bindings` |

[`.github/workflows/codeql.yml`](.github/workflows/codeql.yml) runs GitHub's CodeQL semantic security analysis on every push/PR plus a weekly schedule. [`.github/dependabot.yml`](.github/dependabot.yml) keeps `pip` and GitHub Actions dependencies patched automatically.

Run the same checks locally before pushing:

```bash
pip install -r requirements.txt -r requirements-dev.txt

flake8 .                 # style & error checks
black --check .          # formatting
isort --check .          # import order
bandit -c pyproject.toml -r .   # security static analysis
pip-audit -r requirements.txt   # dependency CVEs
pytest -v                       # unit tests
```

---

## Deployment

### First-time Setup

```bash
# 1. Log in to Azure CLI
az login --tenant "b84f219a-0fcd-4dfa-8476-edcc96f3324c"

# 2. Push App Settings
bash deploy-app-settings.sh

# 3. Wait ~30s for restart, then deploy code
cd "Accounts & Access Email Automation"
func azure functionapp publish accounts-access-email-automation --python
```

### Updating Code Only

```bash
cd "Accounts & Access Email Automation"
func azure functionapp publish accounts-access-email-automation --python
```

### Updating App Settings Only

```bash
bash deploy-app-settings.sh
```

### Enable Portal Test/Run (one-time)

```bash
az functionapp cors add \
  --name "accounts-access-email-automation" \
  --resource-group "ITinfra_automations" \
  --allowed-origins "https://portal.azure.com"
```

---

## Security Notes

| File | Status | Reason |
|---|---|---|
| `config.json` | 🚫 Git-ignored | Contains tenant credentials |
| `local.settings.json` | 🚫 Git-ignored | Contains credentials and storage connection string |
| `tap_audit.json` | 🚫 Git-ignored | Contains PII |
| `*.log` | 🚫 Git-ignored | May contain PII |
| `config.example.json` | ✅ Safe to commit | Placeholder values only |
| `deploy-app-settings.sh` | 🚫 Git-ignored | Contains credentials — never committed; consider Key Vault references in production |

Additional automated safeguards (see [CI/CD & Code Quality](#cicd--code-quality)):
- `bandit` + CodeQL scan every push for static security issues (e.g. missing request timeouts, injection patterns, hardcoded secrets).
- `pip-audit` blocks merges if a runtime dependency has a known CVE.
- `gitleaks` scans every push/PR for accidentally committed credentials.
- A CI step explicitly fails the build if `config.json` is ever present in the repository.
