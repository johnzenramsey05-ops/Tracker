"""Server-side validation for account registration."""

import re


EMAIL_LOCAL = re.compile(
    r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$"
)
DOMAIN_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
TOP_LEVEL_DOMAIN = re.compile(r"^(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9-]{2,59})$", re.IGNORECASE)
USERNAME = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")

REGISTRATION_FIELDS = {"firstName", "lastName", "email", "username", "password"}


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


def validate_registration(data):
    """Return (errors, values); values are safe normalized DB fields."""
    if not isinstance(data, dict) or set(data) != REGISTRATION_FIELDS:
        return (["Provide exactly firstName, lastName, email, username, and password."], None)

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
    if not isinstance(password, str):
        errors.append("Password must be text.")
    else:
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

        name_values = [data["firstName"], data["lastName"]]
        normalized_password = password.casefold()
        for name in name_values:
            if isinstance(name, str) and name.strip() and name.strip().casefold() in normalized_password:
                errors.append("Password must not contain your first or last name.")
                break
        values["password"] = password

    return errors, values if not errors else None
