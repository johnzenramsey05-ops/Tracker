"""Server-side validation for account registration."""

import re
from datetime import date, datetime, timezone


EMAIL_LOCAL = re.compile(
    r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$"
)
DOMAIN_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
TOP_LEVEL_DOMAIN = re.compile(r"^(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9-]{2,59})$", re.IGNORECASE)
USERNAME = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")

REGISTRATION_FIELDS = {"firstName", "lastName", "birthDate", "email", "username", "password"}


# Validates a birth date and checks the minimum account age.
def is_at_least_13(birth_date, today=None):
    """Check a date-only birth date without relying on the server's local timezone."""
    if not isinstance(birth_date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", birth_date):
        return False
    try:
        born = date.fromisoformat(birth_date)
    except ValueError:
        return False

    current_date = today or datetime.now(timezone.utc).date()
    if born > current_date:
        return False
    age = current_date.year - born.year - ((current_date.month, current_date.day) < (born.month, born.day))
    return age >= 13


# Checks password length, character classes, whitespace, and name-based rules.
def validate_password(password, first_name="", last_name=""):
    """Return password policy errors, including names the password must avoid."""
    if not isinstance(password, str):
        return ["Password must be text."]

    errors = []
    if not 12 <= len(password) <= 128:
        errors.append("Password must be 12 to 128 characters long.")
    if any(character.isspace() for character in password):
        errors.append("Password must not contain whitespace.")
    if not re.search(r"[A-Z]", password):
        errors.append("Password must include a capital letter.")
    if not re.search(r"[0-9]", password):
        errors.append("Password must include a number.")
    if not any(not character.isalnum() and not character.isspace() for character in password):
        errors.append("Password must include a symbol.")

    normalized_password = password.casefold()
    for name in (first_name, last_name):
        if isinstance(name, str) and name.strip() and name.strip().casefold() in normalized_password:
            errors.append("Password must not contain your first or last name.")
            break
    return errors


# Validates email syntax and domain labels without sending mail.
def is_valid_email(email):
    if not isinstance(email, str) or len(email) > 254 or email.strip() != email:
        return False

    if email.count("@") != 1:
        return False

    local, domain = email.split("@")
    if not local or len(local) > 64 or not EMAIL_LOCAL.fullmatch(local):
        return False
    if not domain or len(domain) > 253:
        return False

    labels = domain.split(".")
    if len(labels) < 2 or not all(
        len(label) <= 63 and DOMAIN_LABEL.fullmatch(label) for label in labels
    ):
        return False

    return bool(TOP_LEVEL_DOMAIN.fullmatch(labels[-1]))


# Validates registration fields and returns normalized database values.
def validate_registration(data):
    """Return (errors, values); values are safe normalized DB fields."""
    if not isinstance(data, dict) or set(data) != REGISTRATION_FIELDS:
        return (["Provide exactly firstName, lastName, birthDate, email, username, and password."], None)

    errors = []
    values = {}

    for request_name, db_name in (("firstName", "fname"), ("lastName", "lname")):
        value = data[request_name]
        if not isinstance(value, str):
            errors.append(f"{request_name} must be text.")
            continue
        value = value.strip()
        if not value:
            errors.append(f"{request_name} is required.")
        elif len(value) > 50:
            errors.append(f"{request_name} must be 50 characters or fewer.")
        elif any(ord(character) < 32 for character in value):
            errors.append(f"{request_name} contains invalid control characters.")
        else:
            values[db_name] = value

    if not is_at_least_13(data["birthDate"]):
        errors.append("You must be at least 13 years old to create an account.")

    email = data["email"]
    if not is_valid_email(email):
        errors.append("Enter a valid email address.")
    else:
        values["email"] = email.lower()

    username = data["username"]
    if not isinstance(username, str) or not USERNAME.fullmatch(username.strip()):
        errors.append("Username must be 3 to 50 letters, numbers, dots, hyphens, or underscores.")
    else:
        values["username"] = username.strip().lower()

    password = data["password"]
    errors.extend(validate_password(password, data["firstName"], data["lastName"]))
    if isinstance(password, str):
        values["password"] = password

    return errors, values if not errors else None
