#!/usr/bin/env python3
"""
Temporary Access Pass (TAP) Automation for New Employee Onboarding
==================================================================

This script automates the generation of Temporary Access Passes and
sends welcome emails to new employees on their Date of Joining (DOJ).

Features:
- Generates secure TAP via Microsoft Graph API
- Sends welcome email to personal email address
- Comprehensive logging and audit trail
- Dry-run mode for safe testing
- Error handling and retry logic

Author: IT Team
Last Modified: 2025-01-29
"""

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

try:
    import requests
    from msal import ConfidentialClientApplication
except ImportError:
    print("ERROR: Required packages not installed.")
    print("Run: pip install -r requirements.txt")
    sys.exit(1)


# ============================================================================
# Configuration
# ============================================================================


class Config:
    """Load configuration from config.json"""

    def __init__(self, config_path: str = "config.json"):
        self.config_path = config_path
        self.config = self._load_config()

    def _load_config(self) -> Dict:
        """Load configuration file"""
        try:
            with open(self.config_path, "r") as f:
                return json.load(f)
        except FileNotFoundError:
            logging.error(f"Configuration file not found: {self.config_path}")
            logging.error("Please create config.json from config.example.json")
            sys.exit(1)
        except json.JSONDecodeError as e:
            logging.error(f"Invalid JSON in configuration file: {e}")
            sys.exit(1)

    def get(self, key: str, default=None):
        """Get configuration value"""
        return self.config.get(key, default)


# ============================================================================
# Microsoft Graph API Client
# ============================================================================


class ErrorNotifier:
    """Send immediate error notifications to admins"""

    def __init__(self, graph_client, sender_email: str, admin_emails: str):
        self.graph_client = graph_client
        self.sender_email = sender_email
        self.admin_emails = [email.strip() for email in admin_emails.split(",") if email.strip()]

    def send_error_notification(self, user_email: str, error_message: str, operation: str = "onboarding"):
        """Send immediate error notification to admins"""
        try:
            subject = f"🚨 Onboarding Error Alert - {user_email}"

            body = f"""
            <html>
            <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #f5f5f5;">
                <div style="max-width: 600px; margin: 0 auto; background-color: white; padding: 30px; border-radius: 10px; border-left: 5px solid #dc3545;">
                    <h2 style="color: #dc3545; margin-top: 0;">⚠️ Onboarding Error Alert</h2>
                    
                    <p><strong>Time:</strong> {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")}</p>
                    <p><strong>Operation:</strong> {operation}</p>
                    <p><strong>User:</strong> {user_email}</p>
                    
                    <div style="background-color: #fff3cd; padding: 15px; border-radius: 5px; margin: 20px 0;">
                        <strong style="color: #856404;">Error Details:</strong>
                        <pre style="color: #721c24; margin-top: 10px; white-space: pre-wrap; word-wrap: break-word;">{error_message}</pre>
                    </div>
                    
                    <p style="margin-top: 20px; color: #666;">
                        <strong>Action Required:</strong> Please investigate and process this user manually if needed.
                    </p>
                    
                    <hr style="border: none; border-top: 1px solid #ddd; margin: 20px 0;">
                    <p style="font-size: 12px; color: #999;">
                        This is an automated alert from the Netradyne Onboarding Automation System.
                    </p>
                </div>
            </body>
            </html>
            """

            # Send to all admin emails
            self.graph_client.send_email(from_address=self.sender_email, to_addresses=self.admin_emails, subject=subject, body=body, cc_addresses=[])

            logging.info(f"✓ Error notification sent to admins: {', '.join(self.admin_emails)}")
            return True

        except Exception as e:
            logging.error(f"✗ Failed to send error notification: {str(e)}")
            return False


class GraphAPIClient:
    """
    Microsoft Graph API client for TAP generation and email sending
    """

    GRAPH_ENDPOINT = "https://graph.microsoft.com/v1.0"
    GRAPH_BETA_ENDPOINT = "https://graph.microsoft.com/beta"
    AUTHORITY = "https://login.microsoftonline.com"
    SCOPE = ["https://graph.microsoft.com/.default"]

    def __init__(self, tenant_id: str, client_id: str, client_secret: str):
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.client_secret = client_secret
        self.access_token = None
        self._last_password_error = None
        self._authenticate()

    def _authenticate(self):
        """Authenticate with Azure AD and get access token"""
        logging.info("Authenticating with Microsoft Graph API...")

        app = ConfidentialClientApplication(client_id=self.client_id, client_credential=self.client_secret, authority=f"{self.AUTHORITY}/{self.tenant_id}")

        result = app.acquire_token_for_client(scopes=self.SCOPE)

        if "access_token" in result:
            self.access_token = result["access_token"]
            logging.info("✓ Authentication successful")
        else:
            error = result.get("error_description", result.get("error", "Unknown error"))
            logging.error(f"✗ Authentication failed: {error}")
            raise Exception(f"Authentication failed: {error}")

    def _get_headers(self) -> Dict[str, str]:
        """Get HTTP headers for API requests"""
        return {"Authorization": f"Bearer {self.access_token}", "Content-Type": "application/json"}

    def get_user(self, user_id: str) -> Optional[Dict]:
        """
        Get user details from Azure AD

        Args:
            user_id: User Principal Name or Object ID

        Returns:
            User object or None if not found
        """
        logging.info(f"Fetching user details: {user_id}")

        url = f"{self.GRAPH_ENDPOINT}/users/{user_id}"
        params = {
            # customSecurityAttributes requires CustomSecAttributeAssignment.Read.All permission
            # on the Azure AD app registration to be returned.
            "$select": "id,userPrincipalName,displayName,mail,otherMails,employeeHireDate,jobTitle,department,accountEnabled,employeeType,customSecurityAttributes"
        }

        response = requests.get(url, headers=self._get_headers(), params=params, timeout=30)

        if response.status_code == 200:
            user = response.json()
            logging.info(f"✓ User found: {user.get('displayName')} ({user.get('userPrincipalName')})")
            return user
        elif response.status_code == 404:
            logging.error(f"✗ User not found: {user_id}")
            return None
        else:
            logging.error(f"✗ Error fetching user: {response.status_code} - {response.text}")
            return None

    def create_temporary_access_pass(self, user_id: str, lifetime_minutes: int = 480, is_one_time_use: bool = True) -> Optional[Dict]:
        """
        Generate a Temporary Access Pass for a user

        Args:
            user_id: User Object ID
            lifetime_minutes: TAP validity in minutes (default: 8 hours)
            is_one_time_use: Whether TAP can be used only once

        Returns:
            TAP object with temporaryAccessPass value
        """
        logging.info(f"Generating Temporary Access Pass for user: {user_id}")
        logging.info(f"  Lifetime: {lifetime_minutes} minutes ({lifetime_minutes/60:.1f} hours)")
        logging.info(f"  One-time use: {is_one_time_use}")

        url = f"{self.GRAPH_BETA_ENDPOINT}/users/{user_id}/authentication/temporaryAccessPassMethods"

        payload = {"lifetimeInMinutes": lifetime_minutes, "isUsableOnce": is_one_time_use}

        response = requests.post(url, headers=self._get_headers(), json=payload, timeout=30)

        if response.status_code == 201:
            tap_data = response.json()
            logging.info(f"✓ TAP generated successfully")
            logging.info(f"  TAP ID: {tap_data.get('id')}")
            logging.info(f"  Expires: {tap_data.get('endDateTime')}")
            return tap_data
        else:
            logging.error(f"✗ Failed to generate TAP: {response.status_code}")
            logging.error(f"  Response: {response.text}")
            return None

    def set_temporary_password(self, user_id: str, force_change: bool = True, max_retries: int = 5) -> Optional[str]:
        """
        Set a temporary password for a user (for password change after TAP login)

        Args:
            user_id: User Object ID
            force_change: Force password change on next login
            max_retries: Maximum number of retry attempts (default: 3)

        Returns:
            Temporary password string
        """
        import secrets
        import string
        import time

        # Generate secure temporary password
        chars = string.ascii_letters + string.digits + "!@#$%"
        temp_password = "".join(secrets.choice(chars) for _ in range(12))

        # Ensure it meets complexity requirements
        temp_password = (
            secrets.choice(string.ascii_uppercase)
            + secrets.choice(string.ascii_lowercase)
            + secrets.choice(string.digits)
            + secrets.choice("!@#$%")
            + temp_password[4:]
        )

        logging.info(f"Setting temporary password for user: {user_id}")
        logging.info(f"  Force change on next login: {force_change}")

        url = f"{self.GRAPH_ENDPOINT}/users/{user_id}"

        payload = {"passwordProfile": {"password": temp_password, "forceChangePasswordNextSignIn": force_change}}

        # Retry logic for API failures
        last_error_details = None

        for attempt in range(1, max_retries + 1):
            try:
                logging.info(f"  Attempt {attempt}/{max_retries}: Setting temporary password...")

                response = requests.patch(url, headers=self._get_headers(), json=payload, timeout=30)

                if response.status_code in [200, 204]:
                    logging.info(f"✓ Temporary password set successfully on attempt {attempt}")
                    return temp_password
                elif response.status_code == 401:
                    # Token expired mid-run — re-authenticate and retry
                    logging.warning(f"⚠️ Token expired (attempt {attempt}/{max_retries}). Re-authenticating...")
                    try:
                        self._authenticate()
                    except Exception as auth_err:
                        last_error_details = f"Re-authentication failed: {auth_err}"
                        logging.error(f"  {last_error_details}")
                        break
                    continue
                elif response.status_code == 429:
                    # Rate limiting - wait and retry
                    retry_after = int(response.headers.get("Retry-After", 10))
                    logging.warning(f"⚠️ Rate limited (attempt {attempt}/{max_retries}). Waiting {retry_after}s...")
                    last_error_details = f"Rate limited (429) - Retry-After: {retry_after}s"
                    time.sleep(retry_after)
                    continue
                elif response.status_code in [400, 403]:
                    # Bad request or permission issue
                    error_data = response.json() if response.text else {}
                    error_msg = error_data.get("error", {}).get("message", response.text)
                    error_code = error_data.get("error", {}).get("code", "Unknown")

                    logging.error(f"✗ Password set failed (attempt {attempt}/{max_retries}): {response.status_code}")
                    logging.error(f"  Error Code: {error_code}")
                    logging.error(f"  Error Message: {error_msg}")

                    last_error_details = f"Status {response.status_code}: {error_code} - {error_msg}"

                    # Detect role-protected user: Authorization_RequestDenied on 403
                    # This means the user has a directory role and requires Directory.ReadWrite.All
                    if response.status_code == 403 and "Authorization_RequestDenied" in error_code:
                        last_error_details = (
                            f"Status 403: {error_code} - {error_msg}\n\n"
                            "LIKELY CAUSE: This user has an Azure AD directory role assigned. "
                            "The app registration needs 'Directory.ReadWrite.All' (Application) permission "
                            "to reset passwords for role-assigned users. "
                            "ACTION: Grant 'Directory.ReadWrite.All' in Azure Portal > App Registrations > "
                            "API Permissions, then process this user manually in the meantime."
                        )
                        logging.error(f"  ⚠️  User likely has a directory role — requires Directory.ReadWrite.All")
                        self._last_password_error = last_error_details
                        return None

                    # If it's a generic permission error, don't retry
                    if "permission" in error_msg.lower() or "authorization" in error_msg.lower():
                        logging.error(f"  Permission error - stopping retries")
                        self._last_password_error = last_error_details
                        return None

                    # For other 400/403 errors, wait and retry
                    if attempt < max_retries:
                        wait_time = 3 * attempt  # Linear backoff: 3, 6, 9, 12, 15 seconds
                        logging.info(f"  Retrying in {wait_time}s...")
                        time.sleep(wait_time)
                        continue
                elif response.status_code in [500, 502, 503, 504]:
                    # Server errors - likely transient
                    logging.error(f"✗ Server error (attempt {attempt}/{max_retries}): {response.status_code}")
                    logging.error(f"  Response: {response.text[:500]}")
                    last_error_details = f"Server error {response.status_code}: {response.text[:200]}"

                    if attempt < max_retries:
                        wait_time = 5 * attempt  # Longer backoff for server errors: 5, 10, 15, 20, 25 seconds
                        logging.info(f"  Server error - retrying in {wait_time}s...")
                        time.sleep(wait_time)
                        continue
                else:
                    # Other errors - retry with backoff
                    logging.error(f"✗ Failed to set password (attempt {attempt}/{max_retries}): {response.status_code}")
                    logging.error(f"  Response: {response.text[:500]}")
                    last_error_details = f"HTTP {response.status_code}: {response.text[:200]}"

                    if attempt < max_retries:
                        wait_time = 2**attempt  # Exponential backoff: 2, 4, 8, 16, 32 seconds
                        logging.info(f"  Retrying in {wait_time}s...")
                        time.sleep(wait_time)
                        continue

            except requests.exceptions.Timeout:
                logging.error(f"✗ Request timeout (attempt {attempt}/{max_retries}) after 30s")
                last_error_details = f"Timeout after 30 seconds (attempt {attempt})"
                if attempt < max_retries:
                    logging.info(f"  Retrying after timeout...")
                    time.sleep(5)
                    continue
            except Exception as e:
                logging.error(f"✗ Unexpected error (attempt {attempt}/{max_retries}): {type(e).__name__}")
                logging.error(f"  Details: {str(e)}")
                last_error_details = f"{type(e).__name__}: {str(e)}"
                if attempt < max_retries:
                    time.sleep(5)
                    continue

        # All retries exhausted
        logging.error(f"✗ Failed to set temporary password after {max_retries} attempts")
        logging.error(f"  Last error: {last_error_details}")
        # Store last error on instance so callers can surface it in notifications
        self._last_password_error = last_error_details
        return None

    def send_email(
        self, from_address: str, to_addresses: List[str], subject: str, body: str, cc_addresses: Optional[List[str]] = None, is_html: bool = True
    ) -> bool:
        """
        Send email via Microsoft Graph API

        Args:
            from_address: Sender email (must have SendAs permission)
            to_addresses: List of recipient emails (TO)
            subject: Email subject
            body: Email body (HTML or plain text)
            cc_addresses: Optional list of CC recipients
            is_html: Whether body is HTML

        Returns:
            True if sent successfully
        """
        logging.info(f"Sending email to: {', '.join(to_addresses)}")
        if cc_addresses:
            logging.info(f"  CC: {', '.join(cc_addresses)}")
        logging.info(f"  Subject: {subject}")

        url = f"{self.GRAPH_ENDPOINT}/users/{from_address}/sendMail"

        # Build TO recipients
        to_recipients = [{"emailAddress": {"address": addr}} for addr in to_addresses]

        payload = {
            "message": {"subject": subject, "body": {"contentType": "HTML" if is_html else "Text", "content": body}, "toRecipients": to_recipients},
            "saveToSentItems": "true",
        }

        # Add CC recipients if provided
        if cc_addresses:
            payload["message"]["ccRecipients"] = [{"emailAddress": {"address": addr}} for addr in cc_addresses]

        response = requests.post(url, headers=self._get_headers(), json=payload, timeout=30)

        if response.status_code == 202:
            logging.info(f"✓ Email sent successfully")
            return True
        else:
            logging.error(f"✗ Failed to send email: {response.status_code}")
            logging.error(f"  Response: {response.text}")
            return False

    def list_users(self, select_fields: Optional[List[str]] = None) -> List[Dict]:
        """
        List all users from Azure AD with pagination support.

        Args:
            select_fields: List of user properties to retrieve.

        Returns:
            List of user objects.
        """
        fields = ",".join(select_fields) if select_fields else "id,userPrincipalName,displayName"
        url = f"{self.GRAPH_ENDPOINT}/users"
        params = {"$select": fields, "$top": 999}

        all_users = []
        page = 1

        while url:
            logging.info(f"  Fetching users page {page}...")
            response = requests.get(url, headers=self._get_headers(), params=params if page == 1 else None, timeout=30)

            if response.status_code == 200:
                data = response.json()
                batch = data.get("value", [])
                all_users.extend(batch)
                logging.info(f"  Page {page}: {len(batch)} users (total so far: {len(all_users)})")
                url = data.get("@odata.nextLink")
                page += 1
            elif response.status_code == 401:
                logging.warning("⚠️ Token expired during list_users — re-authenticating...")
                self._authenticate()
                response = requests.get(url, headers=self._get_headers(), params=params if page == 1 else None, timeout=30)
                if response.status_code == 200:
                    data = response.json()
                    batch = data.get("value", [])
                    all_users.extend(batch)
                    url = data.get("@odata.nextLink")
                    page += 1
                else:
                    logging.error(f"✗ list_users failed after re-auth: {response.status_code} - {response.text}")
                    break
            else:
                logging.error(f"✗ list_users failed: {response.status_code} - {response.text}")
                break

        logging.info(f"✓ list_users complete: {len(all_users)} total users retrieved")
        return all_users

    def set_custom_security_attribute(self, user_id: str, attribute_set: str, attribute_name: str, value: str) -> bool:
        """
        Set a Custom Security Attribute on an Azure AD user via Graph API PATCH.

        Used to mark the Day 2 access email lifecycle:
          "Yes"           – IT Engineer sets this after provisioning all app access.
          "Day2EmailSent" – Function sets this after confirming email delivery.

        Azure AD setup:
          Attribute set : Onboarding       (env: CSA_ATTRIBUTE_SET)
          Attribute name: AccessProvisioned  (env: CSA_ATTRIBUTE_NAME)

        Required app permission:
          CustomSecAttributeAssignment.ReadWrite.All

        Args:
            user_id:        Azure AD Object ID or UPN of the user.
            attribute_set:  The Custom Security Attribute set name, e.g. "Onboarding".
            attribute_name: The attribute name inside that set, e.g. "AccessProvisioned".
            value:          String value to store, e.g. "Day2EmailSent".

        Returns:
            True on success (HTTP 200 or 204), False otherwise.
        """
        logging.info(f"Setting customSecurityAttributes.{attribute_set}.{attribute_name} = " f"'{value}' for {user_id}")

        url = f"{self.GRAPH_ENDPOINT}/users/{user_id}"
        payload = {"customSecurityAttributes": {attribute_set: {"@odata.type": "#microsoft.graph.customSecurityAttributeValue", attribute_name: value}}}

        response = requests.patch(url, headers=self._get_headers(), json=payload, timeout=30)

        if response.status_code in (200, 204):
            logging.info(f"✓ Successfully set {attribute_set}.{attribute_name} = '{value}' for {user_id}")
            return True
        else:
            logging.warning(f"⚠️ Failed to set {attribute_set}.{attribute_name} for {user_id}: " f"HTTP {response.status_code} — {response.text[:300]}")
            return False


# ============================================================================
# Email Template Handler
# ============================================================================


class EmailTemplate:
    """Load and format email templates"""

    def __init__(self, template_path: str = "email_template.html"):
        self.template_path = template_path
        self.template = self._load_template()

    def _load_template(self) -> str:
        """Load email template from file"""
        try:
            with open(self.template_path, "r") as f:
                return f.read()
        except FileNotFoundError:
            logging.warning(f"Template file not found: {self.template_path}")
            logging.warning("Using default template")
            return self._get_default_template()

    def _get_default_template(self) -> str:
        """Fallback template if file not found"""
        return """
        <html>
        <body>
            <h2>Welcome to {company_name}!</h2>
            <p>Dear {display_name},</p>
            <p>Your official email account has been created:</p>
            <p><strong>Email ID:</strong> {user_email}</p>
            <p><strong>Temporary Access Pass:</strong> <code>{tap_code}</code></p>
            <p><strong>Valid until:</strong> {expiry_time}</p>
            <p><strong>Sign in at:</strong> <a href="{login_url}">{login_url}</a></p>
            <p>During your first sign-in, you will be prompted to:</p>
            <ul>
                <li>Set your permanent password</li>
                <li>Register Multi-Factor Authentication (MFA)</li>
            </ul>
            <p><em>Note: This pass can only be used once and will expire at the time shown above.</em></p>
            <p>If you need assistance, please contact IT Support.</p>
        </body>
        </html>
        """

    def format(self, **kwargs) -> str:
        """Format template with provided values"""
        return self.template.format(**kwargs)


# ============================================================================
# Audit Logger
# ============================================================================


class AuditLogger:
    """
    Log TAP operations for audit purposes.

    Storage priority:
      1. Azure Blob Storage  – when AzureWebJobsStorage env var is set (production).
         Writes one JSON blob per day: tap-audit-logs/tap_audit_YYYY-MM-DD.json
         Persistent across instances and function restarts.
      2. Local file fallback – for local testing (tap_audit.json in cwd or
         AUDIT_LOG_PATH env var).
    """

    BLOB_CONTAINER = "tap-audit-logs"
    BLOB_NAME_PREFIX = "tap_audit"

    def __init__(self, log_file: Optional[str] = None):
        # Detect Azure Blob Storage availability
        self._conn_str: Optional[str] = os.environ.get("AzureWebJobsStorage") or os.environ.get("AZURE_STORAGE_CONNECTION_STRING")
        self._use_blob = bool(self._conn_str)

        if self._use_blob:
            logging.info("✓ AuditLogger: using Azure Blob Storage (tap-audit-logs container)")
        else:
            # Fall back to local file
            if log_file is None:
                log_file = os.environ.get("AUDIT_LOG_PATH", "tap_audit.json")
            self.log_file = log_file
            log_dir = os.path.dirname(self.log_file)
            if log_dir and not os.path.exists(log_dir):
                try:
                    os.makedirs(log_dir, exist_ok=True)
                except Exception as e:
                    logging.warning(f"⚠️ Could not create audit log dir {log_dir}: {e}")
            logging.info(f"✓ AuditLogger: using local file {self.log_file}")

    # ------------------------------------------------------------------
    # Azure Blob Storage helpers
    # ------------------------------------------------------------------

    def _parse_conn_str(self) -> dict:
        """Parse Azure Storage connection string into a dict."""
        parts: dict = {}
        if not self._conn_str:
            return parts
        for segment in self._conn_str.split(";"):
            if "=" in segment:
                key, _, value = segment.partition("=")
                parts[key] = value
        return parts

    def _blob_url(self, blob_name: str) -> str:
        p = self._parse_conn_str()
        account = p.get("AccountName", "")
        endpoint = p.get("BlobEndpoint") or f"https://{account}.blob.core.windows.net"
        return f"{endpoint}/{self.BLOB_CONTAINER}/{blob_name}"

    def _storage_headers(self, content_length: Optional[int] = None, content_type: str = "application/json") -> dict:
        """Build minimal headers; SAS or SharedKey auth via requests."""
        headers = {"x-ms-version": "2020-04-08"}
        if content_length is not None:
            headers["Content-Length"] = str(content_length)
            headers["x-ms-blob-type"] = "BlockBlob"
            headers["Content-Type"] = content_type
        return headers

    def _sign_request(self, method: str, blob_name: str, content_length: int = 0, content_type: str = "") -> dict:
        """
        Build Shared Key authorisation header for Azure Blob REST API.
        https://docs.microsoft.com/en-us/rest/api/storageservices/authorize-with-shared-key
        """
        import base64
        import hashlib
        import hmac
        from email.utils import formatdate

        p = self._parse_conn_str()
        account = p.get("AccountName", "")
        key_b64 = p.get("AccountKey", "")
        date_str = formatdate(usegmt=True)

        canonicalized_resource = f"/{account}/{self.BLOB_CONTAINER}/{blob_name}"
        canonicalized_headers = f"x-ms-date:{date_str}\nx-ms-version:2020-04-08"

        string_to_sign = "\n".join(
            [
                method,  # VERB
                "",  # Content-MD5
                content_type,  # Content-Type
                "",  # Date (empty when x-ms-date is used)
                canonicalized_headers,
                canonicalized_resource,
            ]
        )

        key_bytes = base64.b64decode(key_b64)
        sig = base64.b64encode(hmac.new(key_bytes, string_to_sign.encode("utf-8"), hashlib.sha256).digest()).decode()

        return {
            "x-ms-date": date_str,
            "x-ms-version": "2020-04-08",
            "Authorization": f"SharedKey {account}:{sig}",
        }

    def _blob_read(self, blob_name: str) -> list:
        """Download blob and return parsed JSON list; [] if not found."""
        import requests as req

        url = self._blob_url(blob_name)
        headers = self._sign_request("GET", blob_name)
        try:
            resp = req.get(url, headers=headers, timeout=10)
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 404:
                return []
            logging.warning(f"⚠️ Blob read {blob_name}: HTTP {resp.status_code}")
            return []
        except Exception as e:
            logging.error(f"❌ Blob read error ({blob_name}): {e}")
            return []

    def _blob_write(self, blob_name: str, data: list) -> bool:
        """Upload data as JSON blob (full overwrite)."""
        import requests as req

        body = json.dumps(data, indent=2).encode("utf-8")
        url = self._blob_url(blob_name)
        headers = self._sign_request("PUT", blob_name, len(body), "application/json")
        headers["Content-Length"] = str(len(body))
        headers["x-ms-blob-type"] = "BlockBlob"
        headers["Content-Type"] = "application/json"
        try:
            resp = req.put(url, headers=headers, data=body, timeout=15)
            if resp.status_code in (200, 201):
                return True
            logging.error(f"❌ Blob write {blob_name}: HTTP {resp.status_code} – {resp.text[:200]}")
            return False
        except Exception as e:
            logging.error(f"❌ Blob write error ({blob_name}): {e}")
            return False

    def _today_blob_name(self) -> str:
        return f"{self.BLOB_NAME_PREFIX}_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.json"

    def _date_blob_name(self, date_str: str) -> str:
        return f"{self.BLOB_NAME_PREFIX}_{date_str}.json"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def log_operation(
        self,
        user_id: str,
        user_email: str,
        display_name: str,
        operation: str,
        status: str,
        tap_id: Optional[str] = None,
        expiry: Optional[str] = None,
        personal_email: Optional[str] = None,
        error: Optional[str] = None,
    ):
        """Append an audit entry to today's log (blob or local file)."""
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "user_id": user_id,
            "user_email": user_email,
            "display_name": display_name,
            "operation": operation,
            "status": status,
            "tap_id": tap_id,
            "expiry": expiry,
            "personal_email": personal_email,
            "error": error,
        }

        if self._use_blob:
            blob_name = self._today_blob_name()
            logs = self._blob_read(blob_name)
            logs.append(entry)
            if self._blob_write(blob_name, logs):
                logging.info(f"✓ Audit log updated in blob: {blob_name}")
            else:
                logging.error(f"✗ Failed to write audit entry to blob: {blob_name}")
        else:
            try:
                logs = []
                if os.path.exists(self.log_file):
                    with open(self.log_file, "r") as f:
                        logs = json.load(f)
                logs.append(entry)
                with open(self.log_file, "w") as f:
                    json.dump(logs, f, indent=2)
                logging.info(f"✓ Audit log updated: {self.log_file}")
            except Exception as e:
                logging.error(f"✗ Failed to write audit log to {self.log_file}: {e}")

    def check_day1_email_sent(self, user_email: str, days_ago: int = 1) -> bool:
        """
        Check if Day 1 welcome email was successfully sent to a user.

        Returns True  – email confirmed sent.
        Returns True  – audit log unavailable (fail-open, so Day 2 is never blocked
                        by a missing/unreadable audit file).
        Returns False – audit log found but no matching Day 1 success entry.

        Args:
            user_email: User's UPN
            days_ago:   Days back to check (default 1 = yesterday)
        """
        target_date = datetime.now(timezone.utc) - timedelta(days=days_ago)
        target_date_str = target_date.strftime("%Y-%m-%d")

        if self._use_blob:
            blob_name = self._date_blob_name(target_date_str)
            logs = self._blob_read(blob_name)
            if not logs:
                # No blob for that day – could be first run or no Day 1 was processed.
                # Fail-open so Day 2 is not silently blocked.
                logging.warning(f"⚠️ No audit blob found for {target_date_str}. " f"Proceeding with Day 2 for {user_email} (fail-open).")
                return True
        else:
            if not os.path.exists(self.log_file):
                logging.warning(f"⚠️ Audit log not found at '{self.log_file}'. " f"Proceeding with Day 2 for {user_email} (fail-open).")
                return True
            try:
                with open(self.log_file, "r") as f:
                    logs = json.load(f)
            except Exception as e:
                logging.error(f"❌ Error reading audit log: {e}")
                return True  # fail-open on read errors

        for entry in logs:
            if (
                entry.get("user_email") == user_email
                and entry.get("operation") == "temp_password_and_email"
                and entry.get("status") == "success"
                and entry.get("timestamp", "").startswith(target_date_str)
            ):
                logging.info(f"  ✅ Day 1 email confirmed in audit for: {user_email}")
                return True

        logging.warning(f"  ⚠️ No Day 1 success record for {user_email} on {target_date_str}")
        return False

    def get_entries_for_date_range(self, start_date: datetime, end_date: datetime) -> list:
        """
        Return all audit entries whose timestamp falls between start_date and end_date (inclusive).
        Used by WeeklyReport to aggregate a full week's data from blob storage.

        In blob mode: reads one blob per calendar day in the range (UTC dates).
        In local mode: reads all entries from the local file and filters by timestamp.
        """
        all_entries = []

        if self._use_blob:
            # Collect every calendar day between start_date and end_date (UTC)
            current = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
            while current <= end_date:
                date_str = current.strftime("%Y-%m-%d")
                blob_name = self._date_blob_name(date_str)
                day_entries = self._blob_read(blob_name)
                if day_entries:
                    logging.info(f"  📂 Read {len(day_entries)} entries from blob {blob_name}")
                    all_entries.extend(day_entries)
                current += timedelta(days=1)
        else:
            if not os.path.exists(self.log_file):
                logging.warning(f"⚠️ Audit log not found: {self.log_file}")
                return []
            try:
                with open(self.log_file, "r") as f:
                    all_entries = json.load(f)
            except Exception as e:
                logging.error(f"❌ Error reading audit log: {e}")
                return []

        # Filter to the requested date range
        result = []
        for entry in all_entries:
            try:
                ts = datetime.fromisoformat(entry.get("timestamp", "").replace("Z", "+00:00"))
                if start_date <= ts <= end_date:
                    result.append(entry)
            except Exception:  # nosec B112 -- intentionally skip malformed audit entries
                continue

        logging.info(f"✅ get_entries_for_date_range: {len(result)} entries in range " f"{start_date.strftime('%Y-%m-%d')} → {end_date.strftime('%Y-%m-%d')}")
        return result


# ============================================================================
# Main Automation Logic
# ============================================================================


class TAPAutomation:
    """Main orchestrator for TAP automation"""

    def __init__(self, config: Config, dry_run: bool = False):
        self.config = config
        self.dry_run = dry_run
        self.graph_client = None
        self.error_notifier = None
        self.email_template = EmailTemplate(config.get("email_template_path", "email_template.html"))
        self.audit_logger = AuditLogger(config.get("audit_log_path", "tap_audit.json"))

        if not dry_run:
            # Initialize Graph API client
            self.graph_client = GraphAPIClient(tenant_id=config.get("tenant_id"), client_id=config.get("client_id"), client_secret=config.get("client_secret"))

            # Initialize Error Notifier
            self.error_notifier = ErrorNotifier(
                graph_client=self.graph_client, sender_email=config.get("sender_email"), admin_emails=config.get("admin_email", "")
            )

    def process_user(self, user_id: str) -> bool:
        """
        Process a single user: generate TAP and send welcome email

        Args:
            user_id: User Principal Name or Object ID

        Returns:
            True if successful
        """
        logging.info("=" * 60)
        logging.info(f"Processing user: {user_id}")
        logging.info("=" * 60)

        if self.dry_run:
            logging.info("🔍 DRY RUN MODE - No actual changes will be made")

        try:
            # Step 1: Get user details
            if self.dry_run:
                logging.info("[DRY RUN] Would fetch user details")
                user = {
                    "id": "test-id",
                    "userPrincipalName": user_id,
                    "displayName": "Test User",
                    "mail": user_id,
                    "otherMails": ["personal@example.com"],
                    "accountEnabled": True,
                    "employeeType": "Regular",
                }
            else:
                user = self.graph_client.get_user(user_id)
                if not user:
                    logging.error("Failed to fetch user details")
                    return False

            # Step 1.5: Validate account is enabled and employee type is valid
            if not user.get("accountEnabled", False):
                logging.warning(f"⚠️ Skipping {user.get('userPrincipalName')} - Account is DISABLED")
                return False

            employee_type = user.get("employeeType", "").strip()
            valid_types = ["Regular", "Intern", "Contractor"]

            if employee_type and employee_type not in valid_types:
                logging.warning(f"⚠️ Skipping {user.get('userPrincipalName')} - Invalid employee type: '{employee_type}'")
                if employee_type.lower() == "terminated":
                    logging.info(f"  ℹ️  Account marked as Terminated")
                return False

            logging.info(f"✓ Account enabled: Yes")
            logging.info(f"✓ Employee type: {employee_type or 'Not specified'}")

            # Step 2: Get personal email
            personal_email = self._get_personal_email(user)
            if not personal_email:
                logging.error("No personal email found for user")
                self.audit_logger.log_operation(
                    user_id=user.get("id"),
                    user_email=user.get("userPrincipalName"),
                    display_name=user.get("displayName"),
                    operation="tap_generation",
                    status="failed",
                    error="No personal email found",
                )
                return False

            # Step 3: Generate temporary password
            if self.dry_run:
                logging.info(f"[DRY RUN] Would generate temporary password")
                # nosec B105 -- dry-run placeholder value, never sent to Azure AD
                temp_password = "TempPass123!"  # nosec B105
            else:
                temp_password = self.graph_client.set_temporary_password(user_id=user["id"], force_change=True)
                if not temp_password:
                    # Capture the actual Graph API error detail from the client
                    api_error = getattr(self.graph_client, "_last_password_error", None)
                    error_msg = "Failed to generate temporary password"
                    detailed_error = f"{error_msg}\n\nGraph API Error: {api_error}" if api_error else error_msg
                    logging.error(error_msg)
                    self.audit_logger.log_operation(
                        user_id=user.get("id"),
                        user_email=user.get("userPrincipalName"),
                        display_name=user.get("displayName"),
                        operation="password_generation",
                        status="failed",
                        personal_email=personal_email,
                        error=detailed_error,
                    )
                    # Send error notification to admins with actual error details
                    if self.error_notifier:
                        self.error_notifier.send_error_notification(
                            user_email=user.get("userPrincipalName"), error_message=detailed_error, operation="Temporary Password Generation"
                        )
                    return False

            # Step 4: Format email
            email_body = self._format_welcome_email(user, temp_password)
            email_subject = self.config.get("email_subject", "Welcome to {company_name} - First Login Instructions")
            email_subject = email_subject.format(company_name=self.config.get("company_name", "Company"))

            # Step 5: Get manager email
            manager_email = self._get_manager_email(user.get("id")) if not self.dry_run else "manager@company.com"

            # Step 6: Prepare email recipients
            to_addresses = [personal_email, user.get("userPrincipalName")]
            cc_addresses = []

            # NOTE: Admin emails are NOT CC'd on welcome emails (they're in IT DL)
            # Admin emails are only used for error notifications and weekly reports

            # Add IT team if configured (supports comma-separated emails)
            it_team = self.config.get("it_team_email")
            if it_team:
                # Split by comma and strip whitespace
                it_emails = [email.strip() for email in it_team.split(",") if email.strip()]
                cc_addresses.extend(it_emails)

            # Add HR team if configured (supports comma-separated emails)
            hr_team = self.config.get("hr_team_email")
            if hr_team:
                # Split by comma and strip whitespace
                hr_emails = [email.strip() for email in hr_team.split(",") if email.strip()]
                cc_addresses.extend(hr_emails)

            # Add manager if found
            if manager_email:
                cc_addresses.append(manager_email)
                logging.info(f"  Added manager to CC: {manager_email}")

            # Step 7: Send email
            if self.dry_run:
                logging.info(f"[DRY RUN] Would send email")
                logging.info(f"[DRY RUN]   TO: {', '.join(to_addresses)}")
                logging.info(f"[DRY RUN]   CC: {', '.join(cc_addresses)}")
                logging.info(f"[DRY RUN]   Subject: {email_subject}")
                logging.info(f"[DRY RUN]   Temp Password: {temp_password}")
                email_sent = True
            else:
                email_sent = self.graph_client.send_email(
                    from_address=self.config.get("sender_email"),
                    to_addresses=to_addresses,
                    subject=email_subject,
                    body=email_body,
                    cc_addresses=cc_addresses if cc_addresses else None,
                    is_html=True,
                )

            # Step 8: Log to audit trail
            if not self.dry_run:
                error_msg = None if email_sent else "Email sending failed"
                self.audit_logger.log_operation(
                    user_id=user.get("id"),
                    user_email=user.get("userPrincipalName"),
                    display_name=user.get("displayName"),
                    operation="temp_password_and_email",
                    status="success" if email_sent else "partial_failure",
                    personal_email=personal_email,
                    error=error_msg,
                )

                # Send error notification if email failed
                if not email_sent and self.error_notifier:
                    self.error_notifier.send_error_notification(
                        user_email=user.get("userPrincipalName"),
                        error_message=f"Temporary password was generated successfully but email delivery failed to {', '.join(to_addresses)}",
                        operation="Email Delivery",
                    )

            if email_sent:
                logging.info("✓ User processed successfully")
                return True
            else:
                logging.warning("⚠ TAP generated but email failed")
                return False

        except Exception as e:
            logging.error(f"✗ Error processing user: {e}", exc_info=True)
            return False

    def _get_personal_email(self, user: Dict) -> Optional[str]:
        """Extract personal email from user object"""
        # Try otherMails first
        other_mails = user.get("otherMails", [])
        if other_mails and len(other_mails) > 0:
            return other_mails[0]

        # Check for custom attribute if configured
        custom_attr = self.config.get("personal_email_attribute")
        if custom_attr and custom_attr in user:
            return user[custom_attr]

        logging.warning("No personal email found in otherMails or custom attribute")
        return None

    def _get_manager_email(self, user_id: str) -> Optional[str]:
        """Get manager email for a user"""
        try:
            if not self.graph_client:
                return None

            url = f"{self.graph_client.GRAPH_ENDPOINT}/users/{user_id}/manager"
            params = {"$select": "userPrincipalName,displayName"}

            headers = self.graph_client._get_headers()
            response = requests.get(url, headers=headers, params=params, timeout=30)

            if response.status_code == 200:
                manager = response.json()
                manager_email = manager.get("userPrincipalName")
                logging.info(f"  Manager found: {manager.get('displayName')} ({manager_email})")
                return manager_email
            else:
                logging.debug(f"No manager found for user (status: {response.status_code})")
                return None
        except Exception as e:
            logging.debug(f"Could not fetch manager: {e}")
            return None

    def _format_welcome_email(self, user: Dict, temp_password: str) -> str:
        """Format the welcome email with user and temporary password"""
        return self.email_template.format(
            company_name=self.config.get("company_name", "Company"),
            display_name=user.get("displayName"),
            user_email=user.get("userPrincipalName"),
            temp_password=temp_password,
            login_url=self.config.get("login_url", "https://login.microsoftonline.com"),
        )


# ============================================================================
# CLI Interface
# ============================================================================


def load_department_config(config_path: str = "department_access_config.json") -> dict:
    """Load department access configuration"""
    import json
    import os

    if not os.path.exists(config_path):
        logging.warning(f"Department config not found: {config_path}, using defaults")
        return {"departments": {}}

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logging.error(f"Failed to load department config: {str(e)}")
        return {"departments": {}}


def detect_department(user: dict, dept_config: dict) -> str:
    """
    Detect user's division based on Azure AD department field
    Maps department names to main divisions using keyword matching
    Returns the division name or 'Default' if not found
    """
    user_dept = user.get("department", "").strip()

    if not user_dept:
        logging.info(f"  No department set for user, using Default")
        return "Default"

    user_dept_lower = user_dept.lower()

    # ========================================================================
    # Product Management Sub-Departments
    # ========================================================================
    product_mgmt_keywords = ["product management", "ux team"]
    if any(keyword in user_dept_lower for keyword in product_mgmt_keywords):
        logging.info(f"  Department '{user_dept}' mapped to: Cloud Division (Product Management)")
        return "Cloud"

    # ========================================================================
    # Sales Sub-Departments
    # ========================================================================
    sales_subdepts = [
        "solutions engineers",
        "strategic partnership insurance",
        "direct sales",
        "channel support",
        "ee",
        "sales enablement",
        "mm",
        "sales mgmt personnel",
        "sdr",
        "account manager",
    ]
    if any(subdept in user_dept_lower for subdept in sales_subdepts):
        logging.info(f"  Department '{user_dept}' mapped to: Sales Division")
        return "Sales"

    # ========================================================================
    # Analytics Sub-Departments
    # ========================================================================
    analytics_keywords = ["analytics"]
    if any(keyword in user_dept_lower for keyword in analytics_keywords):
        logging.info(f"  Department '{user_dept}' mapped to: Analytics Division")
        return "Analytics"

    # ========================================================================
    # Cloud Sub-Departments
    # ========================================================================
    cloud_subdepts = ["product & saas", "engg operations", "tech account mgmt", "tech program mgmt"]
    if any(subdept in user_dept_lower for subdept in cloud_subdepts):
        logging.info(f"  Department '{user_dept}' mapped to: Cloud Division")
        return "Cloud"

    # ========================================================================
    # Device Sub-Departments
    # ========================================================================
    device_subdepts = ["product success", "hardware", "scm", "qa", "tpm", "software"]
    if any(subdept in user_dept_lower for subdept in device_subdepts):
        logging.info(f"  Department '{user_dept}' mapped to: Device Division")
        return "Device"

    # ========================================================================
    # Customer Success Sub-Departments
    # ========================================================================
    customer_success_subdepts = [
        "technical support",
        "implementation/field enablement",
        "implementation",
        "field enablement",
        "account manager (cs)",
        "cs operations",
        "cs-international",
        "csm",
        "enterprise implementation",
    ]
    if any(subdept in user_dept_lower for subdept in customer_success_subdepts):
        logging.info(f"  Department '{user_dept}' mapped to: Customer Support Division")
        return "Customer Support"

    # ========================================================================
    # Marketing Sub-Departments
    # ========================================================================
    marketing_subdepts = ["growth marketing", "corporate marketing", "product marketing"]
    if any(subdept in user_dept_lower for subdept in marketing_subdepts):
        logging.info(f"  Department '{user_dept}' mapped to: Marketing Division")
        return "Marketing"

    # ========================================================================
    # Finance Sub-Departments
    # ========================================================================
    finance_subdepts = ["finance transformation", "controllership", "fp&a"]
    if any(subdept in user_dept_lower for subdept in finance_subdepts):
        logging.info(f"  Department '{user_dept}' mapped to: Finance")
        return "Finance"

    # ========================================================================
    # HR Sub-Departments
    # ========================================================================
    hr_subdepts = ["admin", "comp and ben", "hrbp", "hr ops", "talent acquisition", "learning & tm"]
    if any(subdept in user_dept_lower for subdept in hr_subdepts):
        logging.info(f"  Department '{user_dept}' mapped to: HR")
        return "HR"

    # ========================================================================
    # Standalone Departments (not subdivided)
    # ========================================================================
    # Legal Department
    legal_keywords = ["legal", "legal patent", "legal commercial"]
    if any(keyword in user_dept_lower for keyword in legal_keywords):
        logging.info(f"  Department '{user_dept}' mapped to: Default Division (Legal)")
        return "Default"

    # Rev Ops Department
    if "rev ops" in user_dept_lower:
        logging.info(f"  Department '{user_dept}' mapped to: Default Division (Rev Ops)")
        return "Default"

    # Biz Ops Department
    if "biz ops" in user_dept_lower:
        logging.info(f"  Department '{user_dept}' mapped to: Default Division (Biz Ops)")
        return "Default"

    # BSG Department
    if "bsg" in user_dept_lower:
        logging.info(f"  Department '{user_dept}' mapped to: Cloud Division (BSG)")
        return "Cloud"

    # IT Department
    if user_dept_lower == "it":
        logging.info(f"  Department '{user_dept}' mapped to: Cloud Division (IT)")
        return "Cloud"

    # Infosec Department
    if "infosec" in user_dept_lower:
        logging.info(f"  Department '{user_dept}' mapped to: Cloud Division (Infosec)")
        return "Cloud"

    logging.info(f"  Department '{user_dept}' not matched, using Default")
    return "Default"


def generate_department_specific_content(department: str, dept_config: dict) -> str:
    """Generate HTML content for division-specific applications"""

    dept_data = dept_config.get("divisions", {}).get(department, dept_config.get("divisions", {}).get("Default", {}))
    applications = dept_data.get("applications", [])

    if not applications:
        return """
            <p style="margin: 0; color: #666666; font-size: 14px; font-style: italic; font-family: 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;">
                Additional applications specific to your role will be communicated by your manager.
            </p>
        """

    html = '<table style="width: 100%; margin: 15px 0;">'

    for app in applications:
        description = app.get("description", "")
        url = app.get("url", "")

        if url:
            description += f'<br><a href="{url}" style="display: inline-block; margin-top: 8px; padding: 6px 12px; background-color: #00A387; color: white; text-decoration: none; border-radius: 4px; font-size: 13px;">Click Here to Raise Ticket</a>'

        html += f"""
        <tr>
            <td style="padding: 12px; border-bottom: 1px solid #e0e0e0;">
                <strong style="color: #1a1a1a;">{app.get('name', '')}</strong><br>
                <span style="color: #666666; font-size: 14px;">{description}</span>
            </td>
        </tr>
        """

    html += "</table>"

    return html


def send_day2_followup_email(user: dict, graph_client, config: dict, dept_config: dict) -> bool:
    """
    Send Day 2 follow-up email with account access information

    Args:
        user: User object from Azure AD
        graph_client: GraphAPIClient instance
        config: Configuration dictionary
        dept_config: Department configuration dictionary

    Returns:
        True if email sent successfully, False otherwise
    """
    try:
        display_name = user.get("displayName", "")
        upn = user.get("userPrincipalName", "")

        logging.info(f"📧 Preparing Day 2 follow-up email for: {display_name} ({upn})")

        # Get personal email
        other_mails = user.get("otherMails", [])
        personal_email = other_mails[0] if other_mails else None

        if not personal_email:
            logging.warning(f"  No personal email found for {upn}, using UPN only")

        # Detect division
        department = detect_department(user, dept_config)
        dept_data = dept_config.get("divisions", {}).get(department, dept_config.get("divisions", {}).get("Default", {}))

        # Generate department-specific content
        dept_content = generate_department_specific_content(department, dept_config)

        # Load email template
        template_path = "email_template_day2.html"
        if not os.path.exists(template_path):
            logging.error(f"  Day 2 email template not found: {template_path}")
            return False

        with open(template_path, "r", encoding="utf-8") as f:
            email_body = f.read()

        # Replace placeholders
        email_body = email_body.format(
            display_name=display_name,
            department_icon=dept_data.get("icon", "🏢"),
            department_name=dept_data.get("name", "Your Team"),
            department_specific_content=dept_content,
        )

        # Prepare email addresses - Day 2 emails go to official email only
        to_addresses = [upn]

        # CC manager and teams
        cc_addresses = []

        # Add manager
        manager_id = user.get("manager", {}).get("id") if isinstance(user.get("manager"), dict) else user.get("manager")
        if manager_id:
            try:
                manager = graph_client.get_user(manager_id)
                manager_email = manager.get("mail") or manager.get("userPrincipalName")
                if manager_email:
                    cc_addresses.append(manager_email)
                    logging.info(f"  Added manager to CC: {manager_email}")
            except Exception as e:
                logging.warning(f"  Could not fetch manager: {str(e)}")

        # Add IT/HR teams if configured
        it_team = config.get("it_team_email")
        if it_team:
            it_emails = [email.strip() for email in it_team.split(",") if email.strip()]
            cc_addresses.extend(it_emails)

        hr_team = config.get("hr_team_email")
        if hr_team:
            hr_emails = [email.strip() for email in hr_team.split(",") if email.strip()]
            cc_addresses.extend(hr_emails)

        # Send email
        email_subject = config.get("email_subject_day2", "Welcome to Netradyne | Your Accounts and Accesses")

        email_sent = graph_client.send_email(
            from_address=config.get("sender_email"),
            to_addresses=to_addresses,
            subject=email_subject,
            body=email_body,
            cc_addresses=cc_addresses if cc_addresses else None,
            is_html=True,
        )

        if email_sent:
            logging.info(f"✅ Day 2 follow-up email sent successfully to {display_name}")
            return True
        else:
            logging.error(f"❌ Failed to send Day 2 follow-up email to {display_name}")
            return False

    except Exception as e:
        logging.error(f"❌ Error sending Day 2 follow-up email: {str(e)}")
        return False


def alert_csa_unreadable(
    graph_client,
    config: dict,
    region: str,
    doj_date: str,
    matched_count: int,
    csa_set: str = "Onboarding",
) -> bool:
    """
    Alert admins when Day 2 users matched their DOJ but NONE returned a readable
    Custom Security Attribute.

    This is the "silent failure" fingerprint: Microsoft Graph returns
    customSecurityAttributes as null (HTTP 200, no error) when the calling service
    principal lacks the "Attribute Assignment Reader" Entra directory role. Without
    this alert the run would exit cleanly with 0 emails and no notification — exactly
    the incident this guards against.

    Args:
        graph_client:  Authenticated GraphAPIClient.
        config:        Dict with sender_email and admin_email.
        region:        Region label for the subject line, e.g. "India".
        doj_date:      The DOJ date that was being processed (YYYY-MM-DD).
        matched_count: How many users matched DOJ + region but had a null CSA.
        csa_set:       CSA set name (for the message body).

    Returns:
        True if the alert email was sent.
    """
    admin_list = [e.strip() for e in (config.get("admin_email") or "").split(",") if e.strip()]
    sender = config.get("sender_email")

    if not admin_list or not sender:
        logging.error("🚨 CSA unreadable but no admin_email/sender_email configured — cannot alert.")
        return False

    logging.error(
        f"🚨 {matched_count} {region} user(s) matched DOJ {doj_date} but NONE returned a readable "
        f'"{csa_set}" attribute — likely missing "Attribute Assignment Reader" role. Alerting admins.'
    )

    subject = f"🚨 Day 2 Email ({region}) — Custom Security Attribute unreadable, 0 emails sent"
    body = f"""
    <html>
    <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #f5f5f5;">
        <div style="max-width: 640px; margin: 0 auto; background: #fff; padding: 30px; border-radius: 10px; border-left: 5px solid #dc3545;">
            <h2 style="color: #dc3545; margin-top: 0;">⚠️ Day 2 Email Blocked — {region}</h2>
            <p><strong>Time:</strong> {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")}</p>
            <p><strong>DOJ processed:</strong> {doj_date}</p>
            <p><strong>Users matched (DOJ + region):</strong> {matched_count}</p>
            <div style="background: #fff3cd; padding: 15px; border-radius: 5px; margin: 20px 0; color: #856404;">
                All {matched_count} matched user(s) returned an empty/null
                <code>customSecurityAttributes.{csa_set}</code>. Microsoft Graph returns this
                attribute as <strong>null</strong> (HTTP 200, no error) when the app
                <strong>"TAP Automation - Welcome Email"</strong> is missing the
                <strong>"Attribute Assignment Reader"</strong> Entra directory role.
            </div>
            <p style="color:#666;"><strong>Action required:</strong> Assign the
            <em>Attribute Assignment Reader</em> role to the service principal, then
            re-run the Day 2 backfill (<code>ManualTrigger_DateDay2?date={doj_date}</code>).</p>
            <hr style="border:none;border-top:1px solid #ddd;margin:20px 0;">
            <p style="font-size:12px;color:#999;">Automated alert from the Netradyne Onboarding Automation System.</p>
        </div>
    </body>
    </html>
    """

    try:
        return graph_client.send_email(
            from_address=sender,
            to_addresses=admin_list,
            subject=subject,
            body=body,
            is_html=True,
        )
    except Exception as e:
        logging.error(f"🚨 Failed to send CSA-unreadable alert: {e}")
        return False


def setup_logging(verbose: bool = False):
    """Setup logging configuration"""
    log_level = logging.DEBUG if verbose else logging.INFO
    log_format = "%(asctime)s [%(levelname)s] %(message)s"

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    console_handler.setFormatter(logging.Formatter(log_format))

    # File handler
    file_handler = logging.FileHandler("tap_automation.log")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter(log_format))

    # Root logger
    logging.basicConfig(level=log_level, handlers=[console_handler, file_handler])


def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(
        description="Temporary Access Pass (TAP) Automation for New Employee Onboarding",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Process a single user (dry run)
  python tap_automation.py --user john.doe@company.com --dry-run
  
  # Process a single user (production)
  python tap_automation.py --user john.doe@company.com
  
  # Process multiple users
  python tap_automation.py --user user1@company.com --user user2@company.com
  
  # Verbose logging
  python tap_automation.py --user john.doe@company.com --verbose
        """,
    )

    parser.add_argument("--user", action="append", help="User Principal Name or Object ID to process (can be specified multiple times)")

    parser.add_argument("--dry-run", action="store_true", help="Simulate operations without making actual changes")

    parser.add_argument("--verbose", action="store_true", help="Enable verbose logging")

    parser.add_argument("--config", default="config.json", help="Path to configuration file (default: config.json)")

    args = parser.parse_args()

    # Setup logging
    setup_logging(args.verbose)

    logging.info("=" * 60)
    logging.info("TAP Automation Script Started")
    logging.info("=" * 60)

    if args.dry_run:
        logging.info("🔍 DRY RUN MODE ENABLED - No changes will be made")

    # Load configuration
    config = Config(args.config)

    # Initialize automation
    automation = TAPAutomation(config, dry_run=args.dry_run)

    # Process users
    if not args.user:
        logging.error("No users specified. Use --user flag.")
        parser.print_help()
        sys.exit(1)

    success_count = 0
    failure_count = 0

    for user_id in args.user:
        if automation.process_user(user_id):
            success_count += 1
        else:
            failure_count += 1

    # Summary
    logging.info("=" * 60)
    logging.info("Processing Complete")
    logging.info(f"  Successful: {success_count}")
    logging.info(f"  Failed: {failure_count}")
    logging.info("=" * 60)

    sys.exit(0 if failure_count == 0 else 1)


if __name__ == "__main__":
    main()
