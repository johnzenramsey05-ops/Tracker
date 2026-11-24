/* exported login, forgotPassword, changePassword, goToCreateAccount, createAccount, goToLogin, openSearch, closeSearch, sendResetEmail, logout, getLocation, shareLocation, closePopup, toggleMenu, SOS, cancelSOS, call911 */
let sessionCsrfToken = "";

document.addEventListener("DOMContentLoaded", async () => {
    if (document.body.dataset.requireAuth !== "true") {
        return;
    }

    try {
        const response = await fetch("/api/auth/me", {
            credentials: "same-origin"
        });
        if (!response.ok) {
            window.location.replace("LoginPage.html");
            return;
        }

        const result = await response.json();
        sessionCsrfToken = result.csrfToken || "";
        document.body.classList.add("is-authenticated");
    } catch (_error) {
        window.location.replace("LoginPage.html");
    }
});
//check login info
async function login() {
    const identity = document.getElementById("usernameOrEmail").value.trim();
    const password = document.getElementById("password").value;
    const message = document.getElementById("loginMessage");
    const button = document.querySelector(".primary-button");

    if (!identity || !password) {
        message.textContent = "Enter your username or email and password.";
        return;
    }

    button.disabled = true;
    message.textContent = "Signing in...";

    try {
        const response = await fetch("/api/auth/login", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "same-origin",
            body: JSON.stringify({
                usernameOrEmail: identity,
                password
            })
        });
        const result = await response.json().catch(() => ({}));

        if (!response.ok) {
            message.textContent = result.error || "Sign in failed. Check your details and try again.";
            return;
        }

        sessionCsrfToken = result.csrfToken || "";
        window.location.href = "HomePage.html";
    } catch (_error) {
        message.textContent = "Could not reach CyberTrak. Check that the backend is running and try again.";
    } finally {
        button.disabled = false;
    }
}
function forgotPassword() {
    window.location.href = "ForgotPassword.html";
}
function changePassword() {
    window.location.href = "ChangePassword.html";
}
//from login page to create account page
function goToCreateAccount() {
    window.location.href = "CreateAccount.html";
}
async function createAccount() {
    const userName = document.getElementById("userName").value;
    const firstName = document.getElementById("firstName").value;
    const lastName = document.getElementById("lastName").value;
    const email = document.getElementById("email").value;
    const password = document.getElementById("password").value;
    const confirmPassword = document.getElementById("confirmPassword").value;
    const message = document.getElementById("registrationMessage");
    const errors = window.CyberTrakValidation.validateRegistration({
        firstName,
        lastName,
        username: userName,
        email,
        password,
        confirmPassword
    });

    if (errors.length > 0) {
        message.textContent = errors.join(" ");
        return;
    }

    const submitButton = document.querySelector(".primary-butoon");
    submitButton.disabled = true;
    message.textContent = "Creating your account...";

    try {
        const response = await fetch("/api/users/register", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "same-origin",
            body: JSON.stringify({
                firstName,
                lastName,
                email,
                username: userName,
                password
            })
        });
        const result = await response.json().catch(() => ({}));

        if (!response.ok) {
            const errors = Array.isArray(result.errors)
                ? result.errors
                : [result.error || "Account creation failed. Please try again."];
            message.textContent = errors.join(" ");
            return;
        }

        message.textContent = "Account created. Redirecting you to login...";
        window.setTimeout(() => {
            window.location.href = "LoginPage.html";
        }, 900);
    } catch (_error) {
        message.textContent = "Could not reach CyberTrak. Check that the backend is running and try again.";
    } finally {
        submitButton.disabled = false;
    }
}
function goToLogin() {
    window.location.href = "LoginPage.html";
}

function openSearch() {
    document.getElementById("searchButton").style.display = "none";

    const container = document.getElementById("search-container");
    container.style.display = "flex";

    document.getElementById("searchInput").focus();
}
function closeSearch() {

    document.getElementById("search-container").style.display = "none";
    document.getElementById("searchInput").value = "";

    document.getElementById("searchButton").style.display = "flex";
}
function shareLocation() {
    if (navigator.geolocation) {
        navigator.geolocation.getCurrentPosition(function (position) {
            // Handle the user's location
            const latitude = position.coords.latitude;
            const longitude = position.coords.longitude;

            console.log("Latitude: " + latitude);
            console.log("Longitude: " + longitude);
            closePopup();
        },
        function (error) {
            console.error("Location permission denied");
            closePopup();
            }
        );
    }
}
function closePopup() {
    document.getElementById("popup").style.display = "none";
}

//the menu button toggles the menu options to show or hide
function toggleMenu() {
    const menuOptions = document.getElementById("menuOptions");
    menuOptions.style.display = menuOptions.style.display === "block" ? "none" : "block";
}
//sos button
let sosTimer;
let countdownTime = 5;
function SOS() {
    const popup = document.getElementById("sosPopup");
    popup.style.display = "flex";

    countdownTime = 5;
    document.getElementById("countdown").textContent = countdownTime;
    clearInterval(sosTimer);

    sosTimer = setInterval(function() {
        countdownTime--;

        document.getElementById("countdown").textContent = countdownTime;

        if (countdownTime <= 0) {
            clearInterval(sosTimer);

            document.getElementById("countdown").textContent = "Need help?";
        }
    }, 1000);
}
//cancel sos
function cancelSOS() {
    clearInterval(sosTimer);
    document.getElementById("sosPopup").style.display = "none";
}
//call 911
function call911() {
    clearInterval(sosTimer);
    window.location.href = "tel:911";
}
//send reset email
function sendResetEmail() {
    const email = document.getElementById("resetEmail").value.trim();

    if (email === "") {
        document.getElementById("resetMessage").textContent =
            "Please enter your email.";
        return;
    }

    document.getElementById("resetMessage").textContent =
        "Password reset instructions have been sent to your email.";
}
//appearance
const appearanceOptions = document.querySelectorAll(
    'input[name="appearance"]'
);

function applyAppearance(mode) {
    const root = document.documentElement;

    if (mode === "system") {
        // Follow the phone or computer's theme
        const isDark = window.matchMedia(
            "(prefers-color-scheme: dark)"
        ).matches;

        root.setAttribute("data-theme", isDark ? "dark" : "light");

    } else if (mode === "auto") {
        // Light during the day, dark at night
        updateAutoTheme();

    } else {
        root.setAttribute("data-theme", mode);
    }
}

function updateAutoTheme() {
    const hour = new Date().getHours();

    // Light mode from 6 AM to 5:59 PM
    const isDaytime = hour >= 6 && hour < 18;

    document.documentElement.setAttribute(
        "data-theme",
        isDaytime ? "light" : "dark"
    );
}

// Update theme when a setting is selected
appearanceOptions.forEach(option => {
    option.addEventListener("change", () => {
        const selectedMode = option.value;

        localStorage.setItem("appearance", selectedMode);
        applyAppearance(selectedMode);
    });
});

// Follow system theme changes in real time
const systemTheme = window.matchMedia(
    "(prefers-color-scheme: dark)"
);

systemTheme.addEventListener("change", () => {
    if (localStorage.getItem("appearance") === "system") {
        applyAppearance("system");
    }
});

// Load the saved preference
const savedMode = localStorage.getItem("appearance") || "system";

const selectedOption = document.querySelector(
    `input[name="appearance"][value="${savedMode}"]`
);

if (selectedOption) {
    selectedOption.checked = true;
}

applyAppearance(savedMode);

// Recheck auto scheduling when the page becomes active
document.addEventListener("visibilitychange", () => {
    if (
        !document.hidden &&
        localStorage.getItem("appearance") === "auto"
    ) {
        updateAutoTheme();
    }
});

async function logout(event) {
    if (event) {
        event.preventDefault();
    }

    try {
        if (!sessionCsrfToken) {
            const sessionResponse = await fetch("/api/auth/me", {
                credentials: "same-origin"
            });
            if (!sessionResponse.ok) {
                window.location.replace("LoginPage.html");
                return;
            }
            const session = await sessionResponse.json();
            sessionCsrfToken = session.csrfToken || "";
        }

        const response = await fetch("/api/auth/logout", {
            method: "POST",
            headers: { "X-CSRF-Token": sessionCsrfToken },
            credentials: "same-origin"
        });
        if (response.ok || response.status === 401) {
            window.location.replace("LoginPage.html");
            return;
        }
        window.alert("Could not sign out. Please try again.");
    } catch (_error) {
        window.alert("Could not reach CyberTrak. Check your connection and try again.");
    }
}







//Get user location
let map;
let marker;
function getLocation() {
    if (!navigator.geolocation) {
        document.getElementById("locationMessage").textContent =
            "Geolocation is not supported.";
        return;
    }
    navigator.geolocation.getCurrentPosition(showPosition, locationError);
}

function showPosition(position) {
    const coords = position && position.coords;
    const latitude = coords && coords.latitude;
    const longitude = coords && coords.longitude;
    if (
        !Number.isFinite(latitude) ||
        !Number.isFinite(longitude) ||
        latitude < -90 ||
        latitude > 90 ||
        longitude < -180 ||
        longitude > 180
    ) {
        locationError({ code: 2 });
        return;
    }

    if (!map) {
        map = L.map("map").setView([latitude, longitude], 15);

        L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
            { attribution: "&copy; OpenStreetMap contributors" }).addTo(map);
    } else {
        map.setView([latitude, longitude], 15);
    }
    if (marker) {
        marker.setLatLng([latitude, longitude]);
    } else {
        marker = L.marker([latitude, longitude])
            .addTo(map)
            .bindPopup("You are here!")
            .openPopup();
    }
    document.getElementById("locationMessage").textContent =
        "Your location has been found.";
}

function locationError(error) {
    console.log("Unable to get your location.");
    const messages = {
        1: "Location permission was denied.",
        2: "Your location is unavailable.",
        3: "The location request timed out."
    };
    const message = error && messages[error.code]
        ? messages[error.code]
        : "Unable to get your location.";
    document.getElementById("locationMessage").textContent = message;
}
