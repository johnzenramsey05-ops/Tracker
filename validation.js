/* Shared account-form validation for the browser and the Node test suite. */
(function (root) {
    // Checks the local part and each domain label to catch malformed email addresses.
    function isValidEmail(email) {
        if (typeof email !== "string" || email.length > 254 || email.trim() !== email) {
            return false;
        }

        const at = email.lastIndexOf("@");
        if (at < 1 || at !== email.indexOf("@")) {
            return false;
        }

        const local = email.slice(0, at);
        const domain = email.slice(at + 1);
        const localPartPattern = /^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$/;
        if (local.length > 64 || !localPartPattern.test(local) || domain.length > 253) {
            return false;
        }

        const labels = domain.split(".");
        if (labels.length < 2) {
            return false;
        }

        const validLabel = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/;
        if (!labels.every(label => label.length <= 63 && validLabel.test(label))) {
            return false;
        }

        const topLevelDomain = labels[labels.length - 1];
        return /^[A-Za-z]{2,63}$/.test(topLevelDomain)
            || /^xn--[A-Za-z0-9-]{2,59}$/i.test(topLevelDomain);
    }

    // Enforces the browser-visible password rules before the request reaches the backend.
    function validatePassword(password, firstName, lastName) {
        const errors = [];
        if (typeof password !== "string" || password.length < 12) {
            errors.push("Password must be at least 12 characters long.");
        }
        if (typeof password !== "string" || !/[A-Z]/.test(password)) {
            errors.push("Password must include a capital letter.");
        }
        if (typeof password !== "string" || !/[0-9]/.test(password)) {
            errors.push("Password must include a number.");
        }
        if (typeof password !== "string" || !/[^A-Za-z0-9\s]/.test(password)) {
            errors.push("Password must include a symbol.");
        }
        if (typeof password === "string" && /\s/.test(password)) {
            errors.push("Password must not contain whitespace.");
        }

        const normalizedPassword = typeof password === "string" ? password.toLowerCase() : "";
        const names = [firstName, lastName]
            .filter(name => typeof name === "string" && name.trim() !== "")
            .map(name => name.trim().toLowerCase());
        if (names.some(name => normalizedPassword.includes(name))) {
            errors.push("Password must not contain your first or last name.");
        }

        return errors;
    }

    // Validates all sign-up fields and collects user-readable errors for the form.
    function validateRegistration(fields) {
        const errors = [];
        for (const [field, label] of [["firstName", "First"], ["lastName", "Last"]]) {
            const value = fields[field];
            if (typeof value !== "string" || !value.trim()) {
                errors.push(`Your ${label.toLowerCase()} name is required.`);
            } else if (value.trim().length > 50) {
                errors.push(`${label} name must be 50 characters or fewer.`);
            }
        }
        if (!isAtLeast13(fields.birthDate)) {
            errors.push("You must be at least 13 years old to create an account.");
        }
        if (typeof fields.username !== "string" || !fields.username.trim()) {
            errors.push("Enter a username.");
        } else if (!/^[A-Za-z0-9_.-]{3,50}$/.test(fields.username.trim())) {
            errors.push("Username must be 3 to 50 characters and use only letters, numbers, dots, hyphens, or underscores.");
        }
        const email = fields.email;
        if (!isValidEmail(email)) {
            errors.push("Enter a valid email address.");
        }

        errors.push(...validatePassword(fields.password, fields.firstName, fields.lastName));

        if (fields.password !== fields.confirmPassword) {
            errors.push("Passwords do not match.");
        }
        return errors;
    }

    // Uses UTC calendar dates so age checks do not shift with the browser's timezone.
    function isAtLeast13(birthDate, today = new Date()) {
        if (typeof birthDate !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(birthDate)) {
            return false;
        }
        const [year, month, day] = birthDate.split("-").map(Number);
        const born = new Date(Date.UTC(year, month - 1, day));
        if (born.getUTCFullYear() !== year || born.getUTCMonth() !== month - 1 || born.getUTCDate() !== day) {
            return false;
        }
        const currentYear = today.getUTCFullYear();
        const currentMonth = today.getUTCMonth() + 1;
        const currentDay = today.getUTCDate();
        if (year > currentYear || (year === currentYear && (month > currentMonth || (month === currentMonth && day > currentDay)))) {
            return false;
        }
        const age = currentYear - year - ((currentMonth < month || (currentMonth === month && currentDay < day)) ? 1 : 0);
        return age >= 13;
    }

    // Expose the same validators to browser forms and the Node-based test suite.
    const validation = { isValidEmail, validatePassword, validateRegistration, isAtLeast13 };
    root.CyberTrakValidation = validation;
    if (typeof module !== "undefined" && module.exports) {
        module.exports = validation;
    }
})(typeof window !== "undefined" ? window : globalThis);
