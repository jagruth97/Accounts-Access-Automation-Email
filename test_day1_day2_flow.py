#!/usr/bin/env python3
"""
Test complete Day 1 → Day 2 email flow
Simulates Day 1 audit log entry, then tests Day 2 email validation
"""

import json
import os
import sys
from datetime import datetime, timedelta

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from tap_automation import AuditLogger

print("=" * 80)
print("🧪 Day 1 → Day 2 Flow Test")
print("=" * 80)
print()

# Test user
test_user = "prem_testing@netradyne.com"

# Initialize audit logger
audit_logger = AuditLogger()

print("STEP 1: Simulate Day 1 Welcome Email Send")
print("-" * 80)

# Check if audit log exists
if os.path.exists("tap_audit.json"):
    print(f"✅ Audit log found: tap_audit.json")
    with open("tap_audit.json", "r") as f:
        existing_logs = json.load(f)
    print(f"   Existing entries: {len(existing_logs)}")
else:
    print(f"⚠️  Audit log not found - will be created")
    existing_logs = []

print()

# Create a simulated Day 1 audit entry (yesterday)
yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
simulated_entry = {
    "timestamp": f"{yesterday}T07:00:00.000000+00:00",
    "user_id": "test-user-id",
    "user_email": test_user,
    "display_name": "Prem_Testing",
    "operation": "temp_password_and_email",
    "status": "success",
    "tap_id": None,
    "expiry": None,
    "personal_email": "prem.personal@gmail.com",
    "error": None,
}

# Add to audit log
existing_logs.append(simulated_entry)
with open("tap_audit.json", "w") as f:
    json.dump(existing_logs, f, indent=2)

print(f"✅ Simulated Day 1 email entry added to audit log")
print(f"   User: {test_user}")
print(f"   Date: {yesterday}")
print(f"   Operation: temp_password_and_email")
print(f"   Status: success")
print()

print("=" * 80)
print("STEP 2: Check if Day 1 Email Was Sent (Using Audit Logger)")
print("-" * 80)

# Test the check function
day1_sent = audit_logger.check_day1_email_sent(test_user, days_ago=1)

if day1_sent:
    print(f"✅ SUCCESS - Day 1 email was sent to {test_user}")
    print(f"   Day 2 email CAN be sent ✓")
else:
    print(f"❌ FAILED - No Day 1 email record found for {test_user}")
    print(f"   Day 2 email will be SKIPPED ✗")

print()
print("=" * 80)
print("STEP 3: Test Day 2 Email (Will Only Send if Day 1 Was Successful)")
print("-" * 80)
print()
print("Run the following command to test Day 2 email:")
print("  python3 test_day2_email.py")
print()
print("Expected behavior:")
print("  ✓ Day 2 email will check audit log")
print("  ✓ If Day 1 email found → Send Day 2 email")
print("  ✓ If Day 1 email NOT found → Skip and log warning")
print()
print("=" * 80)
