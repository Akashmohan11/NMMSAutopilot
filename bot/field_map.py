"""Field mapping between autopilot.db (students table) and the Mock KSEAB Portal.

Each entry for Sl. No. 12 to 31 defines:
- portal_field: HTML id/name on the portal form
- input_type: "select" or "fill"
- source_type: "student_column" (from students table) or "bot_default" (from settings.yaml -> bot_defaults)
- source_key: column name in students or key in settings.yaml -> bot_defaults
- fallback_default: key in settings.yaml -> bot_defaults if a student column is empty
"""

FIELD_MAP = [
    {"sl_no": 12, "portal_field": "school_type", "input_type": "select", "source_type": "student_column", "source_key": "school_type", "fallback_default": "school_type"},
    {"sl_no": 13, "portal_field": "studying_class", "input_type": "fill", "source_type": "bot_default", "source_key": "studying_class"},
    {"sl_no": 14, "portal_field": "medium_of_instruction", "input_type": "select", "source_type": "bot_default", "source_key": "medium_of_instruction"},
    {"sl_no": 15, "portal_field": "area_type", "input_type": "select", "source_type": "bot_default", "source_key": "area_type"},
    {"sl_no": 16, "portal_field": "disability_status", "input_type": "select", "source_type": "bot_default", "source_key": "disability_status"},
    {"sl_no": 17, "portal_field": "mobile", "input_type": "fill", "source_type": "student_column", "source_key": "mobile"},
    {"sl_no": 18, "portal_field": "annual_income", "input_type": "fill", "source_type": "student_column", "source_key": "annual_income"},
    {"sl_no": 19, "portal_field": "class7_percent", "input_type": "fill", "source_type": "student_column", "source_key": "class7_percent"},
    {"sl_no": 20, "portal_field": "father_education", "input_type": "select", "source_type": "bot_default", "source_key": "father_education"},
    {"sl_no": 21, "portal_field": "mother_education", "input_type": "select", "source_type": "bot_default", "source_key": "mother_education"},
    {"sl_no": 22, "portal_field": "father_occupation", "input_type": "fill", "source_type": "bot_default", "source_key": "father_occupation"},
    {"sl_no": 23, "portal_field": "mother_occupation", "input_type": "fill", "source_type": "bot_default", "source_key": "mother_occupation"},
    {"sl_no": 24, "portal_field": "family_members_count", "input_type": "fill", "source_type": "bot_default", "source_key": "family_members_count"},
    {"sl_no": 25, "portal_field": "brothers_count", "input_type": "fill", "source_type": "bot_default", "source_key": "brothers_count"},
    {"sl_no": 26, "portal_field": "sisters_count", "input_type": "fill", "source_type": "bot_default", "source_key": "sisters_count"},
    {"sl_no": 27, "portal_field": "student_birth_order", "input_type": "fill", "source_type": "bot_default", "source_key": "student_birth_order"},
    {"sl_no": 28, "portal_field": "aadhaar_last4", "input_type": "fill", "source_type": "bot_default", "source_key": "aadhaar_last4"},
    {"sl_no": 29, "portal_field": "bank_account_no", "input_type": "fill", "source_type": "bot_default", "source_key": "bank_account_no"},
    {"sl_no": 30, "portal_field": "bank_ifsc", "input_type": "fill", "source_type": "bot_default", "source_key": "bank_ifsc"},
    {"sl_no": 31, "portal_field": "postal_address", "input_type": "fill", "source_type": "bot_default", "source_key": "postal_address"},
]


def resolve_field_value(mapping: dict, student: dict, bot_defaults: dict) -> str:
    """Return the string value to enter for one mapped portal field."""
    if mapping["source_type"] == "student_column":
        raw = student.get(mapping["source_key"])
        if raw is not None and str(raw).strip() != "":
            return str(raw).strip()
        fallback_key = mapping.get("fallback_default")
        if fallback_key and fallback_key in bot_defaults:
            return str(bot_defaults[fallback_key])
        return ""

    return str(bot_defaults.get(mapping["source_key"], ""))


def demo_default_fields() -> list[str]:
    """Return portal field names whose values come from bot_defaults."""
    return [
        entry["portal_field"]
        for entry in FIELD_MAP
        if entry["source_type"] == "bot_default"
    ]
