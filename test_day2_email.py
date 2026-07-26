"""
Test Day 2 Follow-up Email — LOCAL TESTING MODE
  - No CC to anyone (IT team, HR team, Manager all suppressed)
  - Email goes only TO the test user's official UPN
  - Day 1 audit check is skippable so you can test standalone
  - Shows Custom Security Attribute value and detected division
"""

import copy
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import json

from tap_automation import (
    AuditLogger,
    GraphAPIClient,
    detect_department,
    load_department_config,
    send_day2_followup_email,
)

print("=" * 80)
print("🧪 Day 2 Follow-up Email — LOCAL TEST (No CC)")
print("=" * 80)
print()

# Load config (copy config.example.json → config.json and fill in credentials)
config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
if not os.path.exists(config_path):
    print("❌ config.json not found.")
    print("   Copy config.example.json → config.json and fill in your credentials.")
    sys.exit(1)

with open(config_path, "r") as f:
    config = json.load(f)

# ── Test user ─────────────────────────────────────────────────────────────────
test_user = "prem_testing@netradyne.com"
print(f"📧 Test User : {test_user}")
print(f"🚫 CC        : NONE (testing mode — IT team, HR team, Manager all suppressed)")
print()

# ── Graph API client ──────────────────────────────────────────────────────────
client = GraphAPIClient(tenant_id=config["tenant_id"], client_id=config["client_id"], client_secret=config["client_secret"])

# ── Department config ─────────────────────────────────────────────────────────
dept_config = load_department_config()
print(f"✅ Division config loaded: {len(dept_config.get('divisions', {}))} divisions")
print()

# ── Day 1 audit check (skippable for isolated Day 2 testing) ──────────────────
audit_logger = AuditLogger()
print("🔍 Checking if Day 1 welcome email was sent...")
day1_sent = audit_logger.check_day1_email_sent(test_user, days_ago=1)

if not day1_sent:
    print(f"⚠️  No Day 1 audit record found for {test_user}")
    print()
    print("   In production the Day 2 email would be blocked.")
    print("   For testing you can proceed without it.")
    print()
    response = input("Continue anyway? (yes/no): ").strip().lower()
    if response != "yes":
        print("❌ Cancelled")
        sys.exit(0)
else:
    print(f"✅ Day 1 audit record found for {test_user}")

print()

# ── Fetch user from Azure AD (includes customSecurityAttributes) ───────────────
print("📋 Fetching user from Azure AD...")
user = client.get_user(test_user)

if not user:
    print(f"❌ User not found: {test_user}")
    sys.exit(1)

print(f"✅ User found: {user.get('displayName')}")
print()

# ── Custom Security Attribute check ───────────────────────────────────────────
csa_set = "Onboarding"
csa_name = "AccessProvisioned"
csa = user.get("customSecurityAttributes") or {}
csa_values = csa.get(csa_set) or {}
csa_value = csa_values.get(csa_name, "NOT SET")

# Detected division
division = detect_department(user, dept_config)

print("👤 User Details:")
print(f"   Display Name         : {user.get('displayName')}")
print(f"   UPN                  : {user.get('userPrincipalName')}")
print(f"   Department           : {user.get('department', 'NOT SET')}")
print(f"   Office Loc           : {user.get('officeLocation', 'NOT SET')}")
print(f"   Hire Date            : {user.get('employeeHireDate', 'NOT SET')}")
print(f"   Mapped Division      : {division}")
print()
print(f"🔑 Custom Security Attribute:")
print(f'   {csa_set}.{csa_name} = "{csa_value}"')

if csa_value == "Yes" or csa_value is True:
    print(f"   ✅ Attribute is set to 'Yes' — production timer would send this email")
elif csa_value == "Day2EmailSent":
    print(f"   ℹ️  Day 2 email was already sent for this user in production")
else:
    print(f"   ⚠️  Attribute not yet 'Yes' — in production this user would be SKIPPED")
    print(f"       (Test will bypass this gate and send anyway)")
print()

# ── Strip manager from the user object so no manager CC is added ──────────────
user_for_test = copy.deepcopy(user)
user_for_test.pop("manager", None)

# ── Test config — all CC fields intentionally empty ───────────────────────────
test_config = {
    "tenant_id": config["tenant_id"],
    "client_id": config["client_id"],
    "client_secret": config["client_secret"],
    "sender_email": config["sender_email"],
    "it_team_email": "",  # No CC to IT team during testing
    "hr_team_email": "",  # No CC to HR team during testing
    "admin_email": config["admin_email"],
    "email_subject_day2": "Welcome to Netradyne | Your Accounts and Accesses",
}

print("📧 Email will be sent as:")
print(f"   FROM    : {test_config['sender_email']}")
print(f"   TO      : {user.get('userPrincipalName')}")
print(f"   CC      : (none — testing mode)")
print(f"   SECTION : {division} Applications")
print()
print("⚠️  This sends a REAL email to the TO address above.")
print()
response = input("Send? (yes/no): ").strip().lower()

if response != "yes":
    print("❌ Cancelled")
    sys.exit(0)

print()
print("📤 Sending Day 2 email...")
print()

success = send_day2_followup_email(user_for_test, client, test_config, dept_config)

print()
print("=" * 80)
if success:
    print("✅ Day 2 EMAIL SENT SUCCESSFULLY!")
    print()
    print(f"📬 Check inbox: {user.get('userPrincipalName')}")
    print()
    print("Verify:")
    print("  ✓ Subject  : 'Welcome to Netradyne | Your Accounts and Accesses'")
    print("  ✓ TO       : Official UPN only")
    print("  ✓ CC       : Empty (testing mode)")
    print(f"  ✓ Division : {division} Applications section")
    print("  ✓ Template : Professional HTML formatting")
else:
    print("❌ DAY 2 EMAIL FAILED — check errors above")
print("=" * 80)
