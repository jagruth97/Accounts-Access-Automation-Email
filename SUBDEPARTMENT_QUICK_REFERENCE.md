# Quick Reference: Sub-Department to Division Mapping

## All Sub-Departments Mapping

```
PRODUCT MANAGEMENT
├─ Product Management 1           → Cloud
├─ Product Management 2           → Cloud
├─ Product Management 3           → Cloud
├─ Product Management 4           → Cloud
├─ Product Management 5           → Cloud
├─ Product Management 6           → Cloud
└─ UX Team                         → Cloud

SALES
├─ Solutions Engineers             → Sales
├─ Strategic Partnership Insurance → Sales
├─ Direct Sales                    → Sales
├─ Channel Support                 → Sales
├─ EE (Enterprise Enablement)     → Sales
├─ Sales Enablement               → Sales
├─ MM (Major Accounts)            → Sales
├─ Sales Mgmt Personnel           → Sales
├─ SDR (Sales Development Rep)    → Sales
└─ Account Manager (Sales)        → Sales

ANALYTICS
├─ Analytics 1                     → Analytics
├─ Analytics 2                     → Analytics
├─ Analytics 3                     → Analytics
├─ Analytics 4                     → Analytics
├─ Analytics 5                     → Analytics
└─ Analytics 6                     → Analytics

CLOUD
├─ Product & SAAS                 → Cloud
├─ Engg Operations                → Cloud
├─ Tech Account Mgmt & Tech Pgm   → Cloud
└─ Tech Program Mgmt              → Cloud

DEVICE
├─ Product Success                → Device
├─ Hardware                        → Device
├─ SCM (Supply Chain Mgmt)        → Device
├─ QA (Quality Assurance)         → Device
├─ TPM (Technical Program Mgmt)   → Device
└─ Software                        → Device

CUSTOMER SUCCESS
├─ Technical Support              → Customer Support
├─ Implementation/Field Enablement→ Customer Support
├─ Account Manager (CS)           → Customer Support
├─ CS Operations                  → Customer Support
├─ CS-International               → Customer Support
├─ CSM (Customer Success Mgr)     → Customer Support
└─ Enterprise Implementation      → Customer Support

MARKETING
├─ Growth Marketing               → Marketing
├─ Corporate Marketing            → Marketing
└─ Product Marketing              → Marketing

LEGAL
├─ Legal Patent & Privacy         → Default
└─ Legal Commercial               → Default

REV OPS
└─ Rev Ops                        → Default

BIZ OPS
└─ Biz Ops                        → Default

STANDALONE DEPARTMENTS
├─ BSG                            → Cloud
├─ IT                             → Cloud
└─ Infosec                        → Cloud

FINANCE
├─ Finance Transformation         → Finance
├─ Controllership                 → Finance
└─ FP&A                           → Finance

HR
├─ Admin                          → HR
├─ Comp and Ben                   → HR
├─ HRBP                           → HR
├─ HR Ops                         → HR
├─ Talent Acquisition             → HR
└─ Learning & TM                  → HR
```

## Division Access Templates

| Division | Icon | Email Template | Primary Apps |
|----------|------|---|---|
| Cloud | ☁️ | Cloud Department | AWS, GitHub, Jira, Confluence, Smartsheet, DataDog, Sentry, VPN |
| Device | 💻 | Device Department | AWS, GitHub, Jira, VPN, Admin/Sudo |
| Analytics | 📊 | Analytics Department | GitHub, Jira, Confluence, AWS, VPN, Admin/Sudo |
| Customer Support | 🎧 | Customer Success/Support | Jira, Salesforce, Gainsight |
| Sales | 💼 | Sales Team | Manager-coordinated Sales Tools |
| Marketing | 📢 | Marketing Team | Manager-coordinated Marketing Tools |
| Finance | 💰 | Finance Team | Netsuite, Finance Tools |
| HR | 👥 | HR Team | Standard Apps + HR Tools |
| Default | 🏢 | Your Team | Standard Company Apps Only |

## Implementation Details

**File:** `/Accounts & Access Email Automation/tap_automation.py`
**Function:** `detect_department()` (Lines 1172-1313)
**Method:** Case-insensitive keyword matching
**Fallback:** "Default" division if no match found

## How to Test

```bash
# Test with a specific user department
cd "Accounts & Access Email Automation"
python test_day2_email.py

# The output will show:
# Department 'Product Management 1' mapped to: Cloud Division (Product Management)
# ✅ Division config loaded: 9 divisions
```

## Email Flow

1. New employee created in Azure AD with department = "Product Management 1"
2. Day 1: TAP sent to personal email
3. Day 2: System detects department → Cloud Division
4. Day 2 Email sent with:
   - ☁️ Cloud Department Applications header
   - AWS, GitHub, Jira, Confluence, etc.
   - All common applications

---

**Last Updated:** April 23, 2026
**Total Departments:** 9 divisions covering 63 sub-departments
**Status:** All sub-departments from your requirements are now supported ✅
