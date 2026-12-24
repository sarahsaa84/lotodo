"""Server-side input validation (PB-03, PB-07, PB-08).

The browser checks input too, but the server never trusts it: anything sent
straight to the API goes through these functions before it is stored.
"""

import re
import unicodedata
from datetime import date

TITLE_MAX = 100
DESCRIPTION_MAX = 500
NAME_MAX = 60
EMAIL_MAX = 254
PASSWORD_MIN = 8
PASSWORD_MAX = 128

TASK_STATUSES = ("todo", "done")
TASK_PRIORITIES = ("Low", "Medium", "High")
DEFAULT_PRIORITY = "Medium"
TASK_CATEGORIES = ("Work", "Personal", "Study", "Health")
UPDATABLE_TASK_FIELDS = ("title", "description", "status", "priority",
                         "category", "important", "due_date", "due_time")

_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME_RE = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ValidationError(Exception):
    """Raised with a {field: message} dict when input is invalid."""

    def __init__(self, errors):
        super().__init__(errors)
        self.errors = errors


def _has_control_chars(text, allowed=""):
    return any(unicodedata.category(ch) == "Cc" and ch not in allowed for ch in text)


def _is_invisible(text):
    """True when text has no visible character (Phase 2, BUG-01).

    str.strip() removes spaces but not zero-width and other format characters
    such as U+200B or U+FEFF, so a title made only of them looked blank in the
    list but was still accepted.
    """
    return all(ch.isspace() or unicodedata.category(ch) in ("Cf", "Zs", "Zl", "Zp") for ch in text)


def _require_object(data):
    if not isinstance(data, dict):
        raise ValidationError({"_": "Request body must be a JSON object."})


def _clean_title(value, errors):
    if not isinstance(value, str):
        errors["title"] = "Task title is required."
        return None
    value = value.strip()
    if not value or _is_invisible(value):
        errors["title"] = "Task title can't be empty."
    elif len(value) > TITLE_MAX:
        errors["title"] = f"Task title must be {TITLE_MAX} characters or fewer."
    elif _has_control_chars(value):
        errors["title"] = "Task title contains invalid characters."
    return value


def _clean_description(value, errors):
    if value is None:
        return None
    if not isinstance(value, str):
        errors["description"] = "Description must be text."
        return None
    value = value.strip() or None
    if value is not None:
        if len(value) > DESCRIPTION_MAX:
            errors["description"] = f"Description must be {DESCRIPTION_MAX} characters or fewer."
        elif _has_control_chars(value, allowed="\n\r\t"):
            errors["description"] = "Description contains invalid characters."
    return value


def _clean_priority(value, errors):
    if not isinstance(value, str) or value not in TASK_PRIORITIES:
        errors["priority"] = "Priority must be Low, Medium or High."
        return None
    return value


def _clean_category(value, errors):
    if value is None:
        return None
    if not isinstance(value, str) or value not in TASK_CATEGORIES:
        errors["category"] = "Category must be Work, Personal, Study or Health."
        return None
    return value


def _clean_important(value, errors):
    if not isinstance(value, bool):
        errors["important"] = "Important must be true or false."
        return False
    return value


def _clean_date(value, errors):
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        errors["due_date"] = "Date must look like YYYY-MM-DD."
        return None
    try:
        date.fromisoformat(value)
    except ValueError:
        errors["due_date"] = "That date doesn't exist."
    return value


def _clean_time(value, errors):
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not _TIME_RE.fullmatch(value):
        errors["due_time"] = "Time must look like HH:MM (24-hour)."
        return None
    return value


def require_date_for_time(due_date, due_time):
    """A time of day only makes sense on a date."""
    if due_time and not due_date:
        raise ValidationError({"due_time": "Pick a date before setting a time."})


def validate_task_input(data):
    """Return all fields of a new task cleaned, or raise ValidationError.

    The title is required and may not be blank; the description is optional.
    Priority is 'Low', 'Medium' or 'High', and 'Medium' when it is not sent.
    Category, star, date and time are optional; a time needs a date.
    Any other fields in the request are ignored.
    """
    _require_object(data)
    errors = {}
    cleaned = {
        "title": _clean_title(data.get("title"), errors),
        "description": _clean_description(data.get("description"), errors),
        "priority": _clean_priority(data.get("priority", DEFAULT_PRIORITY), errors),
        "category": _clean_category(data.get("category"), errors),
        "important": _clean_important(data.get("important", False), errors),
        "due_date": _clean_date(data.get("due_date"), errors),
        "due_time": _clean_time(data.get("due_time"), errors),
    }
    if errors:
        raise ValidationError(errors)
    require_date_for_time(cleaned["due_date"], cleaned["due_time"])
    return cleaned


def validate_task_update(data):
    """Validate an edit: title/description (PB-08), status (PB-07) and the tags.

    Only the fields that are sent are changed. The new title follows the same
    rules as when adding a task. Sending "description": null or "" clears the
    description. Status must be 'todo' or 'done', priority 'Low', 'Medium' or
    'High'. null clears category, due_date and due_time. At least one known
    field must be present; anything else in the request is ignored.
    """
    _require_object(data)
    if not any(field in data for field in UPDATABLE_TASK_FIELDS):
        raise ValidationError({"_": "Nothing to update. Send at least one task field."})
    errors = {}
    cleaned = {}
    if "title" in data:
        cleaned["title"] = _clean_title(data["title"], errors)
    if "description" in data:
        cleaned["description"] = _clean_description(data["description"], errors)
    if "status" in data:
        status = data["status"]
        if not isinstance(status, str) or status not in TASK_STATUSES:
            errors["status"] = "Status must be 'todo' or 'done'."
        else:
            cleaned["status"] = status
    if "priority" in data:
        cleaned["priority"] = _clean_priority(data["priority"], errors)
    if "category" in data:
        cleaned["category"] = _clean_category(data["category"], errors)
    if "important" in data:
        cleaned["important"] = _clean_important(data["important"], errors)
    if "due_date" in data:
        cleaned["due_date"] = _clean_date(data["due_date"], errors)
    if "due_time" in data:
        cleaned["due_time"] = _clean_time(data["due_time"], errors)
    if errors:
        raise ValidationError(errors)
    return cleaned


def validate_signup(data):
    _require_object(data)
    errors = {}

    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or _is_invisible(name):
        errors["name"] = "Please enter your full name."
    else:
        name = " ".join(name.split())
        if len(name) > NAME_MAX:
            errors["name"] = f"Name must be {NAME_MAX} characters or fewer."
        elif _has_control_chars(name):
            errors["name"] = "Name contains invalid characters."

    email = data.get("email")
    if not isinstance(email, str) or not email.strip():
        errors["email"] = "Please enter your email."
    else:
        email = email.strip().lower()
        if len(email) > EMAIL_MAX or not _EMAIL_RE.match(email):
            errors["email"] = "Please enter a valid email address."

    password = data.get("password")
    if not isinstance(password, str) or not password:
        errors["password"] = "Please choose a password."
    elif len(password) < PASSWORD_MIN:
        errors["password"] = f"Password must be at least {PASSWORD_MIN} characters."
    elif len(password) > PASSWORD_MAX:
        errors["password"] = f"Password must be {PASSWORD_MAX} characters or fewer."

    if errors:
        raise ValidationError(errors)
    return name, email, password


def validate_login(data):
    _require_object(data)
    errors = {}
    identifier = data.get("identifier")
    password = data.get("password")
    if not isinstance(identifier, str) or not identifier.strip():
        errors["identifier"] = "Please enter your email or username."
    if not isinstance(password, str) or not password:
        errors["password"] = "Please enter your password."
    if errors:
        raise ValidationError(errors)
    return identifier.strip(), password
