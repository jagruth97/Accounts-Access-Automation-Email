"""
Day 2 Follow-up Email - US Region
Runs twice daily:
  - 7:00 AM PST  (15:00 UTC)  — catches users whose attribute was set by end of DOJ
  - 4:00 PM PST  (00:00 UTC next day) — catches users whose attribute was set during DOJ+1 morning

NOTE: The 4 PM PST run fires at midnight UTC (next calendar day in UTC). Using
PST-aware date calculation ensures "yesterday" is always the correct local date
regardless of the UTC day boundary.

Prerequisite gate: Azure AD Custom Security Attribute
  Attribute set : Onboarding          (env: CSA_ATTRIBUTE_SET,  default: "Onboarding")
  Attribute name: AccessProvisioned (env: CSA_ATTRIBUTE_NAME, default: "AccessProvisioned")
  Expected value: "Yes"

IT Engineer sets this to "Yes" after confirming all application access is provisioned.
On success the function writes back "Day2EmailSent" — this acts as the deduplication
lock so the email is never sent twice. No additional tracking is needed.

Required app-registration permission: CustomSecAttributeAssignment.ReadWrite.All
"""

import logging
import os
import sys
from datetime import datetime, timedelta

import azure.functions as func
import pytz

# Add parent directory (Day2_Project root) to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tap_automation import GraphAPIClient, alert_csa_unreadable, load_department_config, send_day2_followup_email


def main(mytimer: func.TimerRequest) -> None:
    """
    Azure Function Timer Trigger for Day 2 Follow-up Emails (US Region)

    Runs twice daily at 7:00 AM PST and 4:00 PM PST.
    Uses US/Pacific local date so both runs always check the correct DOJ —
    critical for the 4 PM PST run which fires at midnight UTC (next UTC day).
    Deduplication: CSA write-back "Day2EmailSent" prevents double sends.
    """
    logging.info("=" * 80)
    logging.info("🇺🇸 Day 2 Follow-up Email - US Region")
    logging.info("=" * 80)

    pst = pytz.timezone("US/Pacific")
    pst_now = datetime.now(pytz.utc).astimezone(pst)
    logging.info(f'⏰ Function triggered at: {pst_now.strftime("%Y-%m-%d %H:%M:%S")} PST')

    yesterday = (pst_now - timedelta(days=1)).strftime("%Y-%m-%d")
    logging.info(f"📅 Looking for users who joined on: {yesterday} (PST)")

    # Custom Security Attribute that holds the IT sign-off flag
    csa_set = os.environ.get("CSA_ATTRIBUTE_SET", "Onboarding")
    csa_name = os.environ.get("CSA_ATTRIBUTE_NAME", "AccessProvisioned")
    logging.info(f"🔑 Day2 readiness attribute: customSecurityAttributes.{csa_set}.{csa_name}")

    try:
        config = {
            "tenant_id": os.environ.get("TENANT_ID"),
            "client_id": os.environ.get("CLIENT_ID"),
            "client_secret": os.environ.get("CLIENT_SECRET"),
            "sender_email": os.environ.get("SENDER_EMAIL"),
            "it_team_email": os.environ.get("IT_TEAM_EMAIL", ""),
            "hr_team_email": os.environ.get("US_HR", ""),
            "admin_email": os.environ.get("ADMIN_EMAIL"),
            "email_subject_day2": os.environ.get("EMAIL_SUBJECT_DAY2", "Welcome to Netradyne | Your Accounts and Accesses"),
        }

        required_keys = ["tenant_id", "client_id", "client_secret", "sender_email", "admin_email"]
        missing_keys = [key for key in required_keys if not config.get(key)]

        if missing_keys:
            error_msg = f"Missing required configuration: {', '.join(missing_keys)}"
            logging.error(f"❌ {error_msg}")
            raise ValueError(error_msg)

        logging.info("✅ Configuration loaded successfully")

        graph_client = GraphAPIClient(tenant_id=config["tenant_id"], client_id=config["client_id"], client_secret=config["client_secret"])
        logging.info("✅ Graph API client initialized")

        dept_config = load_department_config()
        logging.info(f'✅ Division configuration loaded ({len(dept_config.get("divisions", {}))} divisions)')

        valid_employee_types = ["Regular", "Intern", "Contractor"]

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
                "country",
                "state",
                "department",
                "manager",
                "customSecurityAttributes",
            ]
        )
        logging.info(f"✅ Retrieved {len(all_users)} total users")

        users = []
        skipped_type_count = 0
        skipped_location_count = 0
        skipped_no_attr_count = 0
        region_doj_count = 0  # users matching DOJ + region (before CSA gate)
        csa_readable_count = 0  # of those, how many returned a readable CSA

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
            employee_type = user.get("employeeType", "").strip()

            if employee_type and employee_type not in valid_employee_types:
                logging.info(f"⚠️ Skipping {upn} - Employee type: {employee_type}")
                skipped_type_count += 1
                continue

            country_val = (user.get("country") or "").strip().upper()
            state_val = (user.get("state") or "").strip().upper()
            is_us = country_val == "US" or state_val == "USA"

            if not is_us:
                logging.info(f'⚠️ Skipping {upn} - country={user.get("country")} state={user.get("state")} (Not US)')
                skipped_location_count += 1
                continue

            # Gate: IT Engineer must have set CustomSecurityAttribute to "Yes".
            # customSecurityAttributes is unreliable in bulk list responses (Graph
            # can return it as null with HTTP 200), so re-read it with a per-user
            # GET — the documented reliable path.
            region_doj_count += 1
            full_user = graph_client.get_user(user.get("id") or upn)
            csa = (full_user or {}).get("customSecurityAttributes") or {}
            csa_values = csa.get(csa_set) or {}
            day2_ready = csa_values.get(csa_name)

            if csa:
                csa_readable_count += 1

            # Accept string "Yes" or boolean True
            is_provisioned = day2_ready == "Yes" or day2_ready is True

            if not is_provisioned:
                logging.info(f'⏳ Skipping {upn} - {csa_set}.{csa_name} = "{day2_ready}" ' f'(IT Engineer must set to "Yes" after provisioning all app access)')
                skipped_no_attr_count += 1
                continue

            logging.info(f'✅ {upn} - {csa_set}.{csa_name} = "Yes", adding to send list')
            users.append(user)

        logging.info(f"Skipped {skipped_type_count} user(s) - invalid employee type")
        logging.info(f"Skipped {skipped_location_count} user(s) - location not in US")
        logging.info(f'Skipped {skipped_no_attr_count} user(s) - Day2 attribute not "Yes" (access not yet confirmed)')
        logging.info(f"Found {len(users)} US user(s) ready for Day 2 email")

        # Guard: if users matched DOJ but NONE returned a readable CSA, this is the
        # silent-failure mode (missing "Attribute Assignment Reader" role). Alert admins
        # instead of exiting quietly with 0 emails.
        if region_doj_count > 0 and csa_readable_count == 0:
            alert_csa_unreadable(graph_client, config, "US", yesterday, region_doj_count, csa_set)

        if len(users) == 0:
            logging.info("No users ready for Day 2 email today. Exiting.")
            return

        success_count = 0
        failure_count = 0
        failed_users = []

        for user in users:
            display_name = user.get("displayName", "")
            upn = user.get("userPrincipalName", "")

            logging.info(f'\n{"="*60}')
            logging.info(f"Processing: {display_name} ({upn})")
            logging.info(f'{"="*60}')

            try:
                email_sent = send_day2_followup_email(user, graph_client, config, dept_config)

                if email_sent:
                    success_count += 1
                    logging.info(f"✅ Successfully processed: {display_name}")
                    # Write back "Day2EmailSent" to the Custom Security Attribute so
                    # IT Engineers can see confirmation in the Azure AD user profile.
                    user_id = user.get("id")
                    if user_id:
                        marked = graph_client.set_custom_security_attribute(user_id, csa_set, csa_name, "Day2EmailSent")
                        if marked:
                            logging.info(f'  📝 {csa_set}.{csa_name} updated to "Day2EmailSent" for {upn}')
                        else:
                            logging.warning(f"  ⚠️ Could not update {csa_set}.{csa_name} for {upn} — email was still sent")
                else:
                    failure_count += 1
                    failed_users.append(f"{display_name} ({upn})")
                    logging.error(f"❌ Failed to process: {display_name}")

            except Exception as e:
                failure_count += 1
                failed_users.append(f"{display_name} ({upn})")
                logging.error(f"❌ Error processing {display_name}: {str(e)}")

        logging.info("\n" + "=" * 80)
        logging.info("📊 Day 2 Email Summary (US Region)")
        logging.info("=" * 80)
        logging.info(f'Total users ready (attribute = "Yes"): {len(users)}')
        logging.info(f"✅ Successful: {success_count}")
        logging.info(f"❌ Failed: {failure_count}")

        if failed_users:
            logging.info("\n❌ Failed users:")
            for u in failed_users:
                logging.info(f"  - {u}")

        logging.info("=" * 80)
        logging.info("🏁 Day 2 Email Function Completed (US Region)")
        logging.info("=" * 80)

    except Exception as e:
        error_msg = f"Fatal error in Day 2 Email function (US): {str(e)}"
        logging.error(f"❌ {error_msg}")
        raise
