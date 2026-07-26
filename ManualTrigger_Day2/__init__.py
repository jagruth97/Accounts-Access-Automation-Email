"""
Azure Function - HTTP Trigger (Manual Day 2 Email)

Single-user mode  (?user=email@netradyne.com):
  - Bypasses the CustomAttribute gate (IT Engineer explicitly triggered)
  - Useful for testing or re-sending to a specific user

Batch mode (no parameters):
  - Respects the CustomAttribute gate: extensionAttribute1 must be "Yes"
  - Only sends to users whose IT Engineer has confirmed access provisioning

Configurable via env var:
  DAY2_READY_ATTRIBUTE  - which extensionAttribute to check (default: extensionAttribute1)
"""

import json
import logging
import os
import sys
from datetime import datetime, timedelta

import azure.functions as func

# Add parent directory (Day2_Project root) to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tap_automation import AuditLogger, GraphAPIClient, load_department_config, send_day2_followup_email


def main(req: func.HttpRequest) -> func.HttpResponse:
    """
    HTTP-triggered function for manual Day 2 email sending.

    Query Parameters:
      user   - Specific user email (optional). Bypasses the CustomAttribute gate.
               If omitted, processes all yesterday's joiners whose attribute = "Yes".

    Examples:
      Single user (no gate check): ?user=john.doe@netradyne.com
      Batch (gate enforced):        (no parameters)
    """
    logging.info("=" * 80)
    logging.info("📧 Manual Day 2 Email Trigger - Started")
    logging.info("=" * 80)

    user_email = req.params.get("user")
    day2_attr = os.environ.get("DAY2_READY_ATTRIBUTE", "extensionAttribute1")

    if user_email:
        logging.info(f"🎯 Mode: Single user - {user_email} (CustomAttribute gate BYPASSED)")
    else:
        logging.info(f'🎯 Mode: Batch - all yesterday joiners where {day2_attr} = "Yes"')

    config = {
        "tenant_id": os.environ.get("TENANT_ID"),
        "client_id": os.environ.get("CLIENT_ID"),
        "client_secret": os.environ.get("CLIENT_SECRET"),
        "sender_email": os.environ.get("SENDER_EMAIL"),
        "it_team_email": os.environ.get("IT_TEAM_EMAIL", ""),
        "hr_team_email": os.environ.get("HR_TEAM_EMAIL", ""),
        "admin_email": os.environ.get("ADMIN_EMAIL"),
        "email_subject_day2": os.environ.get("EMAIL_SUBJECT_DAY2", "Welcome to Netradyne | Your Accounts and Accesses"),
    }

    required_settings = ["tenant_id", "client_id", "client_secret", "sender_email", "admin_email"]
    missing_settings = [s for s in required_settings if not config.get(s)]

    if missing_settings:
        error_msg = f"Missing required configuration: {', '.join(missing_settings)}"
        logging.error(f"❌ {error_msg}")
        return func.HttpResponse(json.dumps({"error": error_msg, "status": "failed"}), status_code=500, mimetype="application/json")

    try:
        graph_client = GraphAPIClient(tenant_id=config["tenant_id"], client_id=config["client_id"], client_secret=config["client_secret"])
        logging.info("✅ Graph API client initialized")

        dept_config = load_department_config()
        logging.info(f'✅ Division configuration loaded ({len(dept_config.get("divisions", {}))} divisions)')

        audit_logger = AuditLogger()

        results = {
            "status": "success",
            "timestamp": datetime.now().isoformat(),
            "mode": "single_user" if user_email else "batch",
            "day2_attribute": day2_attr,
            "users_processed": 0,
            "successful": 0,
            "failed": 0,
            "skipped_no_day1": 0,
            "skipped_attribute_not_set": 0,
            "details": [],
        }

        # ── Single user mode: IT Engineer explicitly requested, skip gate ──────
        if user_email:
            logging.info(f"📋 Fetching user: {user_email}")
            user = graph_client.get_user(user_email)

            if not user:
                error_msg = f"User not found: {user_email}"
                logging.error(f"❌ {error_msg}")
                results["status"] = "failed"
                results["details"].append({"user": user_email, "error": error_msg})
            else:
                logging.info(f'✅ User found: {user.get("displayName")}')
                logging.info(f'   Department: {user.get("department", "NOT SET")}')
                logging.info("📤 Sending Day 2 email (single-user manual mode — gate bypassed)")

                email_sent = send_day2_followup_email(user, graph_client, config, dept_config)
                results["users_processed"] = 1

                if email_sent:
                    results["successful"] = 1
                    results["details"].append({"user": user_email, "display_name": user.get("displayName"), "status": "success"})
                    logging.info("✅ Day 2 email sent successfully")
                else:
                    results["failed"] = 1
                    results["details"].append({"user": user_email, "display_name": user.get("displayName"), "status": "failed"})
                    logging.error("❌ Day 2 email failed")

        # ── Batch mode: enforce CustomAttribute gate ──────────────────────────
        else:
            yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
            logging.info(f"📅 Processing users who joined on: {yesterday}")

            logging.info("📋 Fetching all users from Azure AD...")
            all_users = graph_client.list_users(
                select_fields=[
                    "id",
                    "userPrincipalName",
                    "displayName",
                    "mail",
                    "otherMails",
                    "employeeHireDate",
                    "accountEnabled",
                    "employeeType",
                    "officeLocation",
                    "usageLocation",
                    "department",
                    "manager",
                    "onPremisesExtensionAttributes",
                ]
            )
            logging.info(f"✅ Retrieved {len(all_users)} total users")

            candidates = []
            skipped_attr = 0

            for user in all_users:
                if not user.get("accountEnabled", False):
                    continue

                hire_date = user.get("employeeHireDate")
                if not hire_date:
                    continue

                hire_date_only = hire_date.split("T")[0]
                if hire_date_only != yesterday:
                    continue

                upn = user.get("userPrincipalName", "")

                # Enforce the IT sign-off gate
                ext_attrs = user.get("onPremisesExtensionAttributes") or {}
                day2_ready = ext_attrs.get(day2_attr) or "No"

                if day2_ready != "Yes":
                    logging.info(f'⏳ Skipping {upn} - {day2_attr} = "{day2_ready}" ' f"(IT Engineer has not confirmed access provisioning)")
                    skipped_attr += 1
                    results["details"].append(
                        {"user": upn, "display_name": user.get("displayName"), "status": "skipped", "reason": f"Day2 attribute ({day2_attr}) not set to 'Yes'"}
                    )
                    continue

                candidates.append(user)

            results["skipped_attribute_not_set"] = skipped_attr
            logging.info(f'Found {len(candidates)} user(s) with {day2_attr} = "Yes"')
            logging.info(f'Skipped {skipped_attr} user(s) - attribute not "Yes"')

            if len(candidates) == 0:
                logging.info("No users ready for Day 2 email. Exiting.")
                results["details"].append({"message": f"No users joined yesterday with {day2_attr} = 'Yes'"})
            else:
                for user in candidates:
                    upn = user.get("userPrincipalName", "")
                    display_name = user.get("displayName", "")

                    logging.info(f'\n{"="*60}')
                    logging.info(f"Processing: {display_name} ({upn})")
                    logging.info(f'{"="*60}')

                    results["users_processed"] += 1

                    if not audit_logger.check_day1_email_sent(upn, days_ago=1):
                        logging.warning(f"⚠️ Skipping - Day 1 email not sent")
                        results["skipped_no_day1"] += 1
                        results["details"].append({"user": upn, "display_name": display_name, "status": "skipped", "reason": "Day 1 email not sent"})
                        continue

                    try:
                        email_sent = send_day2_followup_email(user, graph_client, config, dept_config)

                        if email_sent:
                            results["successful"] += 1
                            results["details"].append({"user": upn, "display_name": display_name, "status": "success"})
                            logging.info(f"✅ Successfully processed: {display_name}")
                        else:
                            results["failed"] += 1
                            results["details"].append({"user": upn, "display_name": display_name, "status": "failed"})
                            logging.error(f"❌ Failed to process: {display_name}")

                    except Exception as e:
                        results["failed"] += 1
                        results["details"].append({"user": upn, "display_name": display_name, "status": "error", "error": str(e)})
                        logging.error(f"❌ Error processing {display_name}: {str(e)}")

        logging.info("\n" + "=" * 80)
        logging.info("📊 Manual Day 2 Email Summary")
        logging.info("=" * 80)
        logging.info(f'Mode: {results["mode"]}')
        logging.info(f'Users processed: {results["users_processed"]}')
        logging.info(f'Skipped (attribute not "Yes"): {results["skipped_attribute_not_set"]}')
        logging.info(f'Skipped (No Day 1): {results["skipped_no_day1"]}')
        logging.info(f'✅ Successful: {results["successful"]}')
        logging.info(f'❌ Failed: {results["failed"]}')
        logging.info("=" * 80)

        return func.HttpResponse(json.dumps(results, indent=2), status_code=200, mimetype="application/json")

    except Exception as e:
        error_msg = f"Fatal error in Manual Day 2 Trigger: {str(e)}"
        logging.error(f"❌ {error_msg}")

        return func.HttpResponse(
            json.dumps({"status": "failed", "error": error_msg, "timestamp": datetime.now().isoformat()}), status_code=500, mimetype="application/json"
        )
