// Checks email, password, and account-form validation cases.
const test = require("node:test");
const assert = require("node:assert/strict");
const {
    isValidEmail,
    validatePassword,
    validateRegistration,
    isAtLeast13
} = require("../validation.js");

const eligibleBirthDate = "2000-01-01";

test("accepts valid addresses from common email providers", () => {
    for (const email of [
        "alex.jones@gmail.com",
        "sam@yahoo.com",
        "taylor@outlook.com",
        "casey@hotmail.com",
        "jordan@icloud.com"
    ]) {
        assert.equal(isValidEmail(email), true, `${email} should be accepted`);
    }
});

test("accepts valid email formats beyond a fixed provider allowlist", () => {
    assert.equal(isValidEmail("first.last+tag@school.edu"), true);
    assert.equal(isValidEmail("person@mail.example.co.uk"), true);
});

test("rejects malformed email addresses", () => {
    for (const email of [
        "plainaddress",
        "@gmail.com",
        "person@",
        "person@gmail",
        "first..last@yahoo.com",
        "person name@outlook.com",
        "person@@gmail.com",
        " person@gmail.com",
        "@email.sss",
        "person@.com",
        "person@email..com",
        "person@-email.com",
        "person@email-.com"
    ]) {
        assert.equal(isValidEmail(email), false, `${email} should be rejected`);
    }
});

test("accepts a 12-character password with capital, number, and symbol", () => {
    assert.deepEqual(validatePassword("SecurePass1!", "Alex", "Jones"), []);
});

test("accepts registration at the 12-character password boundary", () => {
    assert.deepEqual(validateRegistration({
        username: "alexj",
        firstName: "Alex",
        lastName: "Jones",
        birthDate: eligibleBirthDate,
        email: "alex.jones+test@gmail.com",
        password: "SecurePass1!",
        confirmPassword: "SecurePass1!"
    }), []);
});

test("rejects passwords shorter than 12 characters", () => {
    const errors = validatePassword("Abcdefg1!xy", "Alex", "Jones");
    assert.ok(errors.some(error => error.includes("12 characters")));
});

test("rejects passwords without a capital letter, number, or symbol", () => {
    assert.ok(validatePassword("lowercaseonly1!", "Alex", "Jones")
        .some(error => error.includes("capital letter")));
    assert.ok(validatePassword("NoNumberHere!!", "Alex", "Jones")
        .some(error => error.includes("number")));
    assert.ok(validatePassword("NoSymbolHere123", "Alex", "Jones")
        .some(error => error.includes("symbol")));
});

test("rejects a password containing the first name, ignoring case", () => {
    const errors = validatePassword("AlexSecure9!xx", "Alex", "Jones");
    assert.ok(errors.some(error => error.includes("first or last name")));
});

test("rejects a password containing the last name, ignoring case", () => {
    const errors = validatePassword("SafeJONES9!xxx", "Alex", "Jones");
    assert.ok(errors.some(error => error.includes("first or last name")));
});

test("rejects an exactly 12-character password that contains the first name", () => {
    const password = "AlexSecure1!";
    assert.equal(password.length, 12);

    const errors = validatePassword(password, "Alex", "Jones");
    assert.ok(errors.some(error => error.includes("first or last name")));
    assert.equal(errors.some(error => error.includes("12 characters")), false);
});

test("registration rejects a valid email when the 12-character password contains the last name", () => {
    const password = "JonesSafe1!x";
    assert.equal(password.length, 12);

    const errors = validateRegistration({
        username: "alexj",
        firstName: "Alex",
        lastName: "Jones",
        birthDate: eligibleBirthDate,
        email: "alex@yahoo.com",
        password,
        confirmPassword: password
    });
    assert.deepEqual(errors, ["Password must not contain your first or last name."]);
});

test("registration validation rejects invalid email and mismatched passwords", () => {
    const errors = validateRegistration({
        username: "alexj",
        firstName: "Alex",
        lastName: "Jones",
        birthDate: eligibleBirthDate,
        email: "not-an-email",
        password: "SecurePass1!",
        confirmPassword: "DifferentPass1!"
    });
    assert.ok(errors.some(error => error.includes("valid email")));
    assert.ok(errors.some(error => error.includes("do not match")));
});

test("security regression: whitespace alone must not satisfy the symbol rule", () => {
    const password = "Abcdefghij1 ";
    assert.equal(password.length, 12);

    const errors = validatePassword(password, "Alex", "Jones");
    assert.ok(errors.some(error => error.includes("symbol")));
});

test("registration rejects whitespace that the backend does not accept", () => {
    const password = "SecurePass1! xyz";
    const errors = validatePassword(password, "Alex", "Jones");
    assert.ok(errors.includes("Password must not contain whitespace."));
});

test("regression: registration must reject missing required names", () => {
    const errors = validateRegistration({
        username: "alexj",
        firstName: " ",
        lastName: "",
        birthDate: eligibleBirthDate,
        email: "alex.jones@gmail.com",
        password: "SecurePass1!",
        confirmPassword: "SecurePass1!"
    });
    assert.ok(errors.some(error => error.includes("first name")));
    assert.ok(errors.some(error => error.includes("last name")));
});

test("registration rejects a missing or whitespace-only username", () => {
    const fields = {
        username: "   ",
        firstName: "Alex",
        lastName: "Jones",
        birthDate: eligibleBirthDate,
        email: "alex.jones@gmail.com",
        password: "SecurePass1!",
        confirmPassword: "SecurePass1!"
    };

    assert.ok(validateRegistration(fields).some(error => error.includes("username")));

    fields.username = "alexj";
    assert.deepEqual(validateRegistration(fields), []);
});

test("age gate allows 13th birthday and rejects younger, future, or invalid dates", () => {
    const today = new Date("2026-12-02T00:00:00Z");
    assert.equal(isAtLeast13("2013-12-02", today), true);
    assert.equal(isAtLeast13("2013-12-03", today), false);
    assert.equal(isAtLeast13("2027-01-01", today), false);
    assert.equal(isAtLeast13("2013-02-30", today), false);
    assert.equal(isAtLeast13("not-a-date", today), false);
});

test("registration rejects an under-13 birth date", () => {
    const today = new Date();
    const under13Date = `${today.getUTCFullYear() - 12}-01-01`;
    const errors = validateRegistration({
        username: "alexj",
        firstName: "Alex",
        lastName: "Jones",
        birthDate: under13Date,
        email: "alex@example.com",
        password: "SecurePass1!",
        confirmPassword: "SecurePass1!"
    });
    assert.ok(errors.some(error => error.includes("at least 13")));
});
