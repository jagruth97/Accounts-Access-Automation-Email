"""
Unit tests for department/division detection and department-specific HTML
generation. These are pure functions with no network or filesystem
dependency, so they run fully offline in CI.
"""

import pytest

from tap_automation import detect_department, generate_department_specific_content

# ---------------------------------------------------------------------------
# detect_department
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "department, expected_division",
    [
        ("Product Management", "Cloud"),
        ("UX Team", "Cloud"),
        ("Direct Sales", "Sales"),
        ("Solutions Engineers", "Sales"),
        ("Analytics 3", "Analytics"),
        ("Engg Operations", "Cloud"),
        ("Tech Account Mgmt", "Cloud"),
        ("Hardware", "Device"),
        ("QA", "Device"),
        ("Technical Support", "Customer Support"),
        ("CS Operations", "Customer Support"),
        ("Growth Marketing", "Marketing"),
        ("FP&A", "Finance"),
        ("HRBP", "HR"),
        ("Talent Acquisition", "HR"),
        ("Legal Patent", "Default"),
        ("Rev Ops", "Default"),
        ("Biz Ops", "Default"),
        ("BSG", "Cloud"),
        ("IT", "Cloud"),
        ("Infosec", "Cloud"),
        ("Some Completely Unknown Department", "Default"),
        ("", "Default"),
    ],
)
def test_detect_department_maps_known_departments(department, expected_division):
    user = {"department": department}
    assert detect_department(user, {}) == expected_division


def test_detect_department_is_case_insensitive():
    assert detect_department({"department": "hardware"}, {}) == "Device"
    assert detect_department({"department": "HARDWARE"}, {}) == "Device"


def test_detect_department_missing_field_defaults():
    assert detect_department({}, {}) == "Default"


def test_detect_department_strips_whitespace():
    assert detect_department({"department": "  Hardware  "}, {}) == "Device"


# ---------------------------------------------------------------------------
# generate_department_specific_content
# ---------------------------------------------------------------------------


def test_generate_content_renders_applications_with_link():
    dept_config = {
        "divisions": {
            "Cloud": {
                "applications": [
                    {
                        "name": "AWS",
                        "description": "Cloud infrastructure access",
                        "url": "https://example.com/aws-ticket",
                    }
                ]
            }
        }
    }

    html = generate_department_specific_content("Cloud", dept_config)

    assert "AWS" in html
    assert "Cloud infrastructure access" in html
    assert "https://example.com/aws-ticket" in html
    assert "Click Here to Raise Ticket" in html


def test_generate_content_without_url_has_no_ticket_link():
    dept_config = {"divisions": {"Cloud": {"applications": [{"name": "Jira", "description": "Access via SSO"}]}}}

    html = generate_department_specific_content("Cloud", dept_config)

    assert "Jira" in html
    assert "Click Here to Raise Ticket" not in html


def test_generate_content_falls_back_when_no_applications():
    dept_config = {"divisions": {"Cloud": {"applications": []}}}

    html = generate_department_specific_content("Cloud", dept_config)

    assert "communicated by your manager" in html


def test_generate_content_uses_default_division_when_unmapped():
    dept_config = {"divisions": {"Default": {"applications": [{"name": "Email Setup", "description": "Standard"}]}}}

    html = generate_department_specific_content("NonExistentDivision", dept_config)

    assert "Email Setup" in html
