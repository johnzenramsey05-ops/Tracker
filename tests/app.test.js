// Checks isolated frontend behaviors using the test browser fixture.
const assert = require("node:assert/strict");
const test = require("node:test");
const { createApp, createLeafletMock } = require("./app-fixture");

test("page navigation actions lead to their corresponding pages", () => {
    const { app } = createApp();

    app.forgotPassword();
    assert.equal(app.window.location.href, "ForgotPassword.html");
    app.goToCreateAccount();
    assert.equal(app.window.location.href, "CreateAccount.html");
    app.goToLogin();
    assert.equal(app.window.location.href, "LoginPage.html");
});

test("login submits the credentials to the API before opening the home page", async () => {
    const requests = [];
    const { app, elements } = createApp({
        fetch: async (url, options) => {
            requests.push({ url, options });
            return { ok: true, json: async () => ({ csrfToken: "csrf-test" }) };
        }
    });
    elements.get("usernameOrEmail").value = "alex@example.com";
    elements.get("password").value = "SafeExample9!";

    await app.login();

    assert.equal(requests[0].url, "/api/auth/login");
    assert.deepEqual(JSON.parse(requests[0].options.body), {
        usernameOrEmail: "alex@example.com",
        password: "SafeExample9!"
    });
    assert.equal(requests[0].options.credentials, "same-origin");
    assert.equal(app.window.location.href, "HomePage.html");
});

test("password reset rejects blank input and submits an email to the backend", async () => {
    const requests = [];
    const { app, elements } = createApp({
        fetch: async (url, options) => {
            requests.push({ url, options });
            return {
                ok: true,
                json: async () => ({ message: "If an account exists for that email, a reset link will be sent." })
            };
        }
    });
    const email = elements.get("resetEmail");
    const message = elements.get("resetMessage");

    email.value = "   ";
    await app.sendResetEmail();
    assert.equal(message.textContent, "Please enter your email.");

    email.value = "friend@example.com";
    await app.sendResetEmail();
    assert.equal(requests[0].url, "/api/auth/password-reset");
    assert.deepEqual(JSON.parse(requests[0].options.body), { email: "friend@example.com" });
    assert.equal(
        message.textContent,
        "If an account exists for that email, a reset link will be sent."
    );
});

test("password reset submits the token and new password, then reports success", async () => {
    const requests = [];
    const { app, elements } = createApp({
        search: "?token=one-time-token",
        fetch: async (url, options) => {
            requests.push({ url, options });
            return { ok: true, json: async () => ({ message: "Password updated. You can now sign in." }) };
        }
    });
    elements.get("newPassword").value = "SafeExample9!";
    elements.get("confirmNewPassword").value = "SafeExample9!";

    await app.completePasswordReset();

    assert.equal(requests[0].url, "/api/auth/password-reset/confirm");
    assert.deepEqual(JSON.parse(requests[0].options.body), {
        token: "one-time-token",
        password: "SafeExample9!"
    });
    assert.equal(elements.get("resetPasswordMessage").textContent, "Password updated. You can now sign in.");
    assert.equal(elements.get("resetPasswordForm").hidden, true);
});

test("search opens and focuses the input, then clears and closes", () => {
    const { app, elements } = createApp();
    const searchButton = elements.get("searchButton");
    const container = elements.get("search-container");
    const input = elements.get("searchInput");

    app.openSearch();
    assert.equal(searchButton.style.display, "none");
    assert.equal(container.style.display, "flex");
    assert.equal(input.focused, true);

    input.value = "friends nearby";
    app.closeSearch();
    assert.equal(input.value, "");
    assert.equal(container.style.display, "none");
    assert.equal(searchButton.style.display, "flex");
});

test("location reports unsupported browsers without attempting a request", () => {
    const { app, elements } = createApp();

    app.getLocation();

    assert.equal(
        elements.get("locationMessage").textContent,
        "Geolocation is not supported."
    );
});

test("location success initializes the map and updates its marker on later fixes", () => {
    const leaflet = createLeafletMock();
    const { app, elements } = createApp({
        leaflet: leaflet.leaflet,
        navigator: {
            geolocation: {
                getCurrentPosition(success, error) {
                    this.success = success;
                    this.error = error;
                }
            }
        }
    });

    app.getLocation();
    app.navigator.geolocation.success({
        coords: { latitude: 40.015, longitude: -105.2705 }
    });
    assert.equal(
        elements.get("locationMessage").textContent,
        "Your location has been found."
    );

    app.getLocation();
    app.navigator.geolocation.success({
        coords: { latitude: 40.016, longitude: -105.271 }
    });

    assert.deepEqual(leaflet.calls.map, [elements.get("map")]);
    assert.deepEqual(
        leaflet.calls.marker.map(coords => Array.from(coords)),
        [[40.015, -105.2705]]
    );
    assert.deepEqual(
        leaflet.calls.setLatLng.map(coords => Array.from(coords)),
        [[40.016, -105.271]]
    );
    assert.deepEqual(
        leaflet.calls.setView.map(({ coords, zoom }) => ({
            coords: Array.from(coords),
            zoom
        })),
        [
            { coords: [39.5, -98.35], zoom: 4 },
            { coords: [40.015, -105.2705], zoom: 15 },
            { coords: [40.016, -105.271], zoom: 15 }
        ]
    );
});

test("invalid GPS coordinates report an error and preserve the last valid map position", () => {
    const leaflet = createLeafletMock();
    const { app, elements } = createApp({
        leaflet: leaflet.leaflet
    });

    app.showPosition({
        coords: { latitude: 40.015, longitude: -105.2705 }
    });
    app.showPosition({
        coords: { latitude: Number.NaN, longitude: -105.271 }
    });
    app.showPosition({
        coords: { latitude: 91, longitude: -181 }
    });
    app.showPosition({});

    assert.deepEqual(leaflet.calls.setView.map(({ coords, zoom }) => ({
        coords: Array.from(coords),
        zoom
    })), [
        { coords: [39.5, -98.35], zoom: 4 },
        { coords: [40.015, -105.2705], zoom: 15 }
    ]);
    assert.equal(
        elements.get("locationMessage").textContent,
        "Your location is unavailable."
    );
});

test("valid GPS coordinates at the geographic limits are accepted", () => {
    const leaflet = createLeafletMock();
    const { app, elements } = createApp({
        leaflet: leaflet.leaflet
    });

    app.showPosition({
        coords: { latitude: -90, longitude: -180 }
    });
    app.showPosition({
        coords: { latitude: 90, longitude: 180 }
    });

    assert.equal(leaflet.calls.setView.length, 3);
    assert.equal(leaflet.calls.marker.length, 1);
    assert.deepEqual(
        leaflet.calls.setLatLng.map(coords => Array.from(coords)),
        [[90, 180]]
    );
    assert.equal(
        elements.get("locationMessage").textContent,
        "Your location has been found."
    );
});

test("location failures report permission, unavailable, timeout, and unknown errors", () => {
    const { app, elements } = createApp();
    const message = elements.get("locationMessage");

    for (const [error, expected] of [
        [{ code: 1 }, "Location permission was denied."],
        [{ code: 2 }, "Your location is unavailable."],
        [{ code: 3 }, "The location request timed out."],
        [{ code: 99 }, "Unable to get your location."],
        [undefined, "Unable to get your location."]
    ]) {
        app.locationError(error);
        assert.equal(message.textContent, expected);
    }
});

test("one SOS tap immediately sends an alert for the selected event", async () => {
    const requests = [];
    const { app, elements, run } = createApp({
        fetch: async (url, options) => {
            requests.push({ url, options });
            return { ok: true, status: 200, json: async () => ({ recipientCount: 2 }) };
        }
    });
    await run("selectedEventId = 12");

    await app.SOS();

    assert.equal(requests.length, 1);
    assert.equal(requests[0].url, "/api/events/12/sos");
    assert.equal(requests[0].options.method, "POST");
    assert.deepEqual(JSON.parse(requests[0].options.body), {});
    assert.equal(elements.get("countdown").textContent, "Alert sent");
    assert.equal(elements.get("sosMessage").textContent, "Alert sent to 2 event member(s).");
});

test("a non-host can leave the selected event with one action", async () => {
    const requests = [];
    const { app, run } = createApp({
        fetch: async (url, options) => {
            requests.push({ url, options });
            return { ok: true, status: 200, json: async () => ({ status: "left" }) };
        }
    });
    app.refreshEvents = async () => {};
    await run("selectedEventId = 7; selectedEvent = { eventId: 7, role: 'member' }");

    await app.leaveSelectedEvent();

    assert.equal(requests.length, 1);
    assert.equal(requests[0].url, "/api/events/7/leave");
    assert.equal(requests[0].options.method, "POST");
    assert.equal(JSON.parse(requests[0].options.body).constructor, Object);
    assert.equal(app.window.location.href, "");
});

test("active location sharing schedules an eight-second heartbeat and publishes a fresh fix", async () => {
    const requests = [];
    const geolocation = {
        getCurrentPosition(success) {
            success({ coords: { latitude: 34.2, longitude: -89.5, accuracy: 4 } });
        },
        watchPosition() { return 1; },
        clearWatch() {}
    };
    const { app, intervals, run } = createApp({
        navigator: { geolocation },
        fetch: async (url, options) => {
            requests.push({ url, options });
            return { ok: true, status: 200, json: async () => ({ status: "updated" }) };
        }
    });
    await run("locationSharingEventIds.add(7)");

    app.startLocationWatch();
    assert.equal(intervals.length, 1);
    assert.equal(intervals[0].delay, 8000);
    await intervals[0].callback();

    assert.equal(requests.length, 1);
    assert.equal(requests[0].url, "/api/events/7/location");
    assert.deepEqual(JSON.parse(requests[0].options.body), {
        latitude: 34.2,
        longitude: -89.5,
        accuracyMeters: 4
    });
});

test("notifications poll every three seconds independently of event refresh", () => {
    const { app, intervals } = createApp();

    app.startNotificationPolling();

    assert.equal(intervals.length, 1);
    assert.equal(intervals[0].delay, 3000);
    assert.equal(typeof intervals[0].callback, "function");
});
