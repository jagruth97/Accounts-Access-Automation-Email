"""
Azure Function - HTTP Trigger (Manual Day 2 Email by Date)
==========================================================

Purpose
-------
A manual, on-demand backfill trigger for the Day 2 "Accounts and Accesses" email.
It accepts a specific DATE and sends the Day 2 email to every user whose Date of
Joining (employeeHireDate) matches that date AND whose IT sign-off Custom Security
Attribute has been set to "Yes".

This exists to recover from cases where the scheduled regional timers
(Day2Email_India / _UK / _US) did not send — e.g. the day the CSA was set but the
timer read it back as null (see root-cause note below), or the timer window was
missed.

Query parameters
----------------
  date        (required)  Target DOJ to match, format YYYY-MM-DD (e.g. 2025-07-07).
  user        (optional)  Restrict to a single UPN/email. Still requires DOJ match
                          + CSA gate unless ignore_gate=true is also passed.
  ignore_gate (optional)  "true" to bypass the CSA "Yes" gate (use with care —
                          only when IT has manually confirmed access out-of-band).
  dry_run     (optional)  "true" to evaluate + report who WOULD be emailed, without
                          sending anything or writing back the CSA.

Examples
--------
  Backfill all 7-Jul joiners whose CSA = "Yes":
      ?date=2025-07-07
  Preview only (no send):
      ?date=2025-07-07&dry_run=true
  One specific user on that date, bypassing the gate:
      ?date=2025-07-07&user=john.doe@netradyne.com&ignore_gate=true

Root-cause note (why the timers can silently send 0 emails)
-----------------------------------------------------------
`customSecurityAttributes` is only returned by Microsoft Graph when the calling
service principal is assigned the **Attribute Assignment Reader** (or Administrator)
Entra role AND granted CustomSecAttributeAssignment.Read.All. If that directory role
is missing, Graph returns HTTP 200 with `customSecurityAttributes: null` for every
user — no error is raised — so the DOJ + "Yes" gate matches nobody and the run exits
cleanly with 0 sends and no alert.

To be resilient, this function re-reads the CSA with a per-user GET (the most
reliable path) and, if EVERY DOJ-matched user comes back with a null/empty CSA,
it flags a likely permission/role problem in the response so the failure is never
silent again.
"""

import json
import logging
import os
import sys
from datetime import datetime

import azure.functions as func

# Add parent directory (project root) to path so tap_automation is importable
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tap_automation import (
    GraphAPIClient,
    load_department_config,
    send_day2_followup_email,
)

VALID_EMPLOYEE_TYPES = ["Regular", "Intern", "Contractor"]


def _detect_region_hr(user: dict) -> str:
    """
    Determine the correct HR distribution list for a user based on country/state,
    mirroring the region logic used by the scheduled Day2 timers.

    Returns the env var value for the matching region, falling back to HR_TEAM_EMAIL.
    """
    country_val = (user.get("country") or "").strip().upper()
    state_val = (user.get("state") or "").strip().upper()

    is_india = country_val in ["IN", "INDIA"] or state_val in ["IND", "INDIA"]
    is_us = country_val in ["US", "USA", "UNITED STATES"] or state_val in ["USA", "US"]
    is_uk = country_val in ["GB", "UK", "UNITED KINGDOM"] or state_val in ["GBR", "UK", "UNITED KINGDOM"]

    if is_india:
        return os.environ.get("IND_HR", "")
    if is_us:
        return os.environ.get("US_HR", "")
    if is_uk:
        return os.environ.get("UK_HR", "")
    return os.environ.get("HR_TEAM_EMAIL", "")


def _read_csa_value(csa: dict, csa_set: str, csa_name: str):
    """Safely extract customSecurityAttributes.<set>.<name> from a user object."""
    csa = csa or {}
    csa_values = csa.get(csa_set) or {}
    return csa_values.get(csa_name)


def main(req: func.HttpRequest) -> func.HttpResponse:
    logging.info("=" * 80)
    logging.info("📧 Manual Day 2 Email Trigger (by DATE) - Started")
    logging.info("=" * 80)

    # ── Parse & validate input ────────────────────────────────────────────────
    target_date = (req.params.get("date") or "").strip()
    single_user = (req.params.get("user") or "").strip()
    ignore_gate = (req.params.get("ignore_gate") or "").strip().lower() == "true"
    dry_run = (req.params.get("dry_run") or "").strip().lower() == "true"

    if not target_date:
        return func.HttpResponse(
            json.dumps({"status": "failed", "error": "Missing required 'date' parameter. Use ?date=YYYY-MM-DD " "(e.g. ?date=2025-07-07)."}, indent=2),
            status_code=400,
            mimetype="application/json",
        )

    try:
        datetime.strptime(target_date, "%Y-%m-%d")
    except ValueError:
        return func.HttpResponse(
            json.dumps({"status": "failed", "error": f"Invalid date format: '{target_date}'. Expected YYYY-MM-DD."}, indent=2),
            status_code=400,
            mimetype="application/json",
        )

    csa_set = os.environ.get("CSA_ATTRIBUTE_SET", "Onboarding")
    csa_name = os.environ.get("CSA_ATTRIBUTE_NAME", "AccessProvisioned")

    logging.info(f"📅 Target DOJ (employeeHireDate): {target_date}")
    logging.info(f'🔑 CSA gate: customSecurityAttributes.{csa_set}.{csa_name} == "Yes"')
    logging.info(f'🎯 Single user filter: {single_user or "(none — all DOJ matches)"}')
    logging.info(f"⚙️  ignore_gate={ignore_gate}  dry_run={dry_run}")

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
        return func.HttpResponse(json.dumps({"status": "failed", "error": error_msg}, indent=2), status_code=500, mimetype="application/json")

    results = {
        "status": "success",
        "timestamp": datetime.now().isoformat(),
        "target_date": target_date,
        "csa_attribute": f"{csa_set}.{csa_name}",
        "mode": "single_user" if single_user else "batch",
        "ignore_gate": ignore_gate,
        "dry_run": dry_run,
        "doj_matched": 0,
        "csa_readable": 0,
        "csa_null": 0,
        "users_processed": 0,
        "successful": 0,
        "failed": 0,
        "skipped_gate": 0,
        "skipped_type": 0,
        "details": [],
    }

    try:
        graph_client = GraphAPIClient(
            tenant_id=config["tenant_id"],
            client_id=config["client_id"],
            client_secret=config["client_secret"],
        )
        logging.info("✅ Graph API client initialized")

        dept_config = load_department_config()
        logging.info(f'✅ Division configuration loaded ({len(dept_config.get("divisions", {}))} divisions)')

        # ── Step 1: Find users whose DOJ matches the target date ──────────────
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
            ]
        )
        logging.info(f"✅ Retrieved {len(all_users)} total users")

        doj_matches = []
        for user in all_users:
            if not user.get("accountEnabled", False):
                continue

            hire_date = user.get("employeeHireDate")
            if not hire_date:
                continue
            if hire_date.split("T")[0] != target_date:
                continue

            upn = user.get("userPrincipalName", "")
            if single_user and upn.lower() != single_user.lower():
                continue

            employee_type = (user.get("employeeType") or "").strip()
            if employee_type and employee_type not in VALID_EMPLOYEE_TYPES:
                logging.info(f"⚠️ Skipping {upn} - Employee type: {employee_type}")
                results["skipped_type"] += 1
                results["details"].append(
                    {
                        "user": upn,
                        "display_name": user.get("displayName"),
                        "status": "skipped",
                        "reason": f"Invalid employee type: {employee_type}",
                    }
                )
                continue

            doj_matches.append(user)

        results["doj_matched"] = len(doj_matches)
        logging.info(f"📌 {len(doj_matches)} user(s) matched DOJ {target_date}")

        if not doj_matches:
            msg = f"No enabled users with employeeHireDate == {target_date}" + (f" matching user '{single_user}'." if single_user else ".")
            logging.info(msg)
            results["details"].append({"message": msg})
            return func.HttpResponse(json.dumps(results, indent=2), status_code=200, mimetype="application/json")

        # ── Step 2: Per-user GET to reliably read the CSA, then gate + send ────
        send_list = []
        for user in doj_matches:
            upn = user.get("userPrincipalName", "")
            uid = user.get("id")

            # Per-user GET returns customSecurityAttributes reliably (unlike the
            # bulk list, which can silently return null and is the suspected cause
            # of the missed 7-Jul sends).
            full_user = graph_client.get_user(uid or upn) or user
            csa = full_user.get("customSecurityAttributes")
            day2_ready = _read_csa_value(csa, csa_set, csa_name)

            if csa is None or day2_ready is None:
                results["csa_null"] += 1
            else:
                results["csa_readable"] += 1

            is_provisioned = day2_ready == "Yes" or day2_ready is True

            if not is_provisioned and not ignore_gate:
                logging.info(f'⏳ Skipping {upn} - {csa_set}.{csa_name} = "{day2_ready}" ' f'(access not yet confirmed as "Yes")')
                results["skipped_gate"] += 1
                results["details"].append(
                    {
                        "user": upn,
                        "display_name": full_user.get("displayName"),
                        "status": "skipped",
                        "reason": f'{csa_set}.{csa_name} = "{day2_ready}" (not "Yes")',
                    }
                )
                continue

            send_list.append(full_user)

        logging.info(f"✅ {len(send_list)} user(s) passed the gate and will be emailed")

        # ── Step 3: Send Day 2 email (region-aware HR CC) ─────────────────────
        for user in send_list:
            upn = user.get("userPrincipalName", "")
            display_name = user.get("displayName", "")
            uid = user.get("id")

            logging.info(f'\n{"=" * 60}')
            logging.info(f"Processing: {display_name} ({upn})")
            logging.info(f'{"=" * 60}')

            results["users_processed"] += 1

            # Region-aware HR distribution list for the CC line
            user_config = dict(config)
            hr_dl = _detect_region_hr(user)
            if hr_dl:
                user_config["hr_team_email"] = hr_dl

            if dry_run:
                logging.info(f'[DRY RUN] Would send Day 2 email to {upn} (HR CC: {hr_dl or "default"})')
                results["details"].append(
                    {
                        "user": upn,
                        "display_name": display_name,
                        "status": "would_send",
                        "hr_cc": hr_dl or config.get("hr_team_email", ""),
                    }
                )
                continue

            try:
                email_sent = send_day2_followup_email(user, graph_client, user_config, dept_config)

                if email_sent:
                    results["successful"] += 1
                    detail = {
                        "user": upn,
                        "display_name": display_name,
                        "status": "success",
                    }
                    # Dedup write-back so the scheduled timers don't re-send.
                    if uid:
                        marked = graph_client.set_custom_security_attribute(uid, csa_set, csa_name, "Day2EmailSent")
                        detail["csa_writeback"] = "Day2EmailSent" if marked else "failed"
                    results["details"].append(detail)
                    logging.info(f"✅ Successfully processed: {display_name}")
                else:
                    results["failed"] += 1
                    results["details"].append(
                        {
                            "user": upn,
                            "display_name": display_name,
                            "status": "failed",
                        }
                    )
                    logging.error(f"❌ Failed to process: {display_name}")

            except Exception as e:
                results["failed"] += 1
                results["details"].append(
                    {
                        "user": upn,
                        "display_name": display_name,
                        "status": "error",
                        "error": str(e),
                    }
                )
                logging.error(f"❌ Error processing {display_name}: {str(e)}")

        # ── Step 4: Surface the silent-null failure mode ──────────────────────
        if results["doj_matched"] > 0 and results["csa_readable"] == 0 and not ignore_gate:
            warning = (
                f'⚠️ All {results["doj_matched"]} DOJ-matched user(s) returned an empty/null '
                f"{csa_set}.{csa_name}. This usually means the app registration lacks the "
                f'"Attribute Assignment Reader" Entra role (or CustomSecAttributeAssignment.Read.All), '
                f"so Graph returns the attribute as null with HTTP 200 — which is exactly why the "
                f"scheduled timers can send 0 emails without erroring. Verify the role assignment, "
                f"or re-run with &ignore_gate=true if access has been confirmed manually."
            )
            logging.warning(warning)
            results["status"] = "warning"
            results["warning"] = warning

        logging.info("\n" + "=" * 80)
        logging.info("📊 Manual Day 2 Email (by date) Summary")
        logging.info("=" * 80)
        logging.info(f"Target date         : {target_date}")
        logging.info(f'DOJ matched         : {results["doj_matched"]}')
        logging.info(f'CSA readable / null : {results["csa_readable"]} / {results["csa_null"]}')
        logging.info(f'Skipped (gate)      : {results["skipped_gate"]}')
        logging.info(f'Skipped (emp type)  : {results["skipped_type"]}')
        logging.info(f'✅ Successful        : {results["successful"]}')
        logging.info(f'❌ Failed            : {results["failed"]}')
        logging.info("=" * 80)

        return func.HttpResponse(json.dumps(results, indent=2), status_code=200, mimetype="application/json")

    except Exception as e:
        error_msg = f"Fatal error in Manual Day 2 (by date) Trigger: {str(e)}"
        logging.error(f"❌ {error_msg}")
        return func.HttpResponse(
            json.dumps(
                {
                    "status": "failed",
                    "error": error_msg,
                    "timestamp": datetime.now().isoformat(),
                },
                indent=2,
            ),
            status_code=500,
            mimetype="application/json",
        )
