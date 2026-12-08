// Checks interactions across frontend pages, controls, and mocked API responses.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const { createApp, createLeafletMock } = require("./app-fixture");

const repositoryRoot = path.join(__dirname, "..");
const frontendScript = fs.readFileSync(path.join(repositoryRoot, "JavaScript.js"), "utf8");

function loadPage(name) {
    const html = fs.readFileSync(
        path.join(repositoryRoot, name),
        "utf8"
    );
    const scriptReferences = [
        ...html.matchAll(/<script\b[^>]*\bsrc=["']([^"']+)["'][^>]*>/gi)
    ].map(match => match[1]);

    assert.equal(
        scriptReferences.filter(src => src === "JavaScript.js").length,
        1,
        `${name} should load JavaScript.js exactly once`
    );
    return html;
}

function clickButton(app, html, label) {
    const buttons = [...html.matchAll(
        /<button\b([^>]*)>([\s\S]*?)<\/button>/gi
    )];
    const button = buttons.find(([, , content]) =>
        content.replace(/<[^>]*>/g, "").replace(/\s+/g, " ").trim() === label
    );

    assert.ok(button, `Expected a "${label}" button in page markup`);
    const handler = button[1].match(/\bonclick=["']\s*([A-Za-z_$][\w$]*)\s*\(\s*\)\s*["']/i);
    assert.ok(handler, `Expected "${label}" button to call an app function`);
    assert.equal(
        typeof app[handler[1]],
        "function",
        `Expected ${handler[1]} to be defined by JavaScript.js`
    );
    return app[handler[1]]();
}

test("login page submits a username or email to the login API", async () => {
    const html = loadPage("LoginPage.html");
    const requests = [];
    const { app, elements } = createApp({
        fetch: async (url, options) => {
            requests.push({ url, options });
            return { ok: true, json: async () => ({ csrfToken: "csrf-test" }) };
        }
    });

    assert.match(html, /id=["']usernameOrEmail["']/);
    assert.match(html, /id=["']loginMessage["']/);
    elements.get("usernameOrEmail").value = "alexjones";
    elements.get("password").value = "SafeExample9!";
    await clickButton(app, html, "Login");

    assert.equal(requests[0].url, "/api/auth/login");
    assert.deepEqual(JSON.parse(requests[0].options.body), {
        usernameOrEmail: "alexjones",
        password: "SafeExample9!"
    });
    assert.equal(app.window.location.href, "HomePage.html");

    clickButton(app, html, "Forgot Password?");
    assert.equal(app.window.location.href, "ForgotPassword.html");

    clickButton(app, html, "Create Account");
    assert.equal(app.window.location.href, "CreateAccount.html");
});



test("account creation sends validated fields to the registration API", async () => {
    const requests = [];
    const { app, elements } = createApp({
        fetch: async (url, options) => {
            requests.push({ url, options });
            return {
                ok: true,
                status: 201,
                json: async () => ({ userId: 7, username: "alexjones" })
            };
        }
    });
    elements.get("userName").value = "alexjones";
    elements.get("firstName").value = "Alex";
    elements.get("lastName").value = "Jones";
    elements.get("birthDate").value = "2000-01-01";
    elements.get("email").value = "alex.jones@example.com";
    elements.get("password").value = "SafeExample9!";
    elements.get("confirmPassword").value = "SafeExample9!";

    await app.createAccount();

    assert.equal(requests[0].url, "/api/users/register");
    assert.deepEqual(JSON.parse(requests[0].options.body), {
        firstName: "Alex",
        lastName: "Jones",
        birthDate: "2000-01-01",
        email: "alex.jones@example.com",
        username: "alexjones",
        password: "SafeExample9!"
    });
    assert.equal(requests[0].options.credentials, "same-origin");
    assert.equal(app.window.location.href, "LoginPage.html");
});

test("forgot-password page requests a reset link through the backend", async () => {
    const html = loadPage("ForgotPassword.html");
    const requests = [];
    const { app, elements } = createApp({
        fetch: async (url, options) => {
            requests.push({ url, options });
            return { ok: true, json: async () => ({ message: "If an account exists for that email, a reset link will be sent." }) };
        }
    });

    assert.match(html, /id=["']resetEmail["']/);
    assert.match(html, /id=["']resetMessage["']/);
    assert.match(html, /id=["']forgotPasswordForm["']/);
    elements.get("resetEmail").value = "   ";
    await app.sendResetEmail();
    assert.equal(
        elements.get("resetMessage").textContent,
        "Please enter your email."
    );

    elements.get("resetEmail").value = "friend@example.com";
    await app.sendResetEmail();
    assert.equal(requests[0].url, "/api/auth/password-reset");
    assert.equal(
        elements.get("resetMessage").textContent,
        "If an account exists for that email, a reset link will be sent."
    );

    app.goToLogin();
    assert.equal(app.window.location.href, "LoginPage.html");
});

test("reset-password page provides a secure token and new password form", () => {
    const html = loadPage("ResetPassword.html");
    assert.match(html, /data-reset-password=["']true["']/);
    assert.match(html, /id=["']newPassword["']/);
    assert.match(html, /id=["']confirmNewPassword["']/);
    assert.match(frontendScript, /\/api\/auth\/password-reset\/confirm/);
});

test("home page displays the authenticated map, menu, and SOS controls", () => {
    const html = loadPage("HomePage.html");
    const { app } = createApp();

    assert.match(
        html,
        /<script\b[^>]*src=["']https:\/\/unpkg\.com\/leaflet@1\.9\.4\/dist\/leaflet\.js["'][^>]*>/i
    );
    assert.match(html, /id=["']map["']/);
    assert.match(html, /id=["']eventBoundaryLabel["']/);
    assert.match(html, /data-require-auth=["']true["']/);
    assert.match(html, /onclick=["']toggleMenu\(\)["']/);
    assert.match(html, /onclick=["']SOS\(\)["']/);
    assert.match(html, /id=["']eventsList["']/);
    assert.match(html, /onclick=["']manageEvents\(\)["']/);
    assert.equal(typeof app.toggleMenu, "function");
    assert.equal(typeof app.SOS, "function");
    assert.equal(typeof app.manageEvents, "function");
    app.manageEvents();
    assert.equal(app.window.location.href, "ManageEvents.html");
    assert.equal(typeof app.goToFriends, "function");
    app.goToFriends();
    assert.equal(app.window.location.href, "Friends.html");
});

test("Manage Events page links to the dedicated Create Event route", () => {
    const html = loadPage("ManageEvents.html");
    assert.match(html, /id=["']eventsList["']/);
    assert.match(html, /window\.location\.href=['"]CreateEvent\.html['"]/);
});

test("friends page loads the signed-in user's friends and binds friend requests", async () => {
    const html = loadPage("Friends.html");
    assert.match(html, /data-require-auth=["']true["']/);
    assert.match(html, /id=["']friendForm["']/);
    assert.match(html, /id=["']friendIdentity["']/);
    assert.match(html, /id=["']myFriends["']/);
    assert.match(html, /id=["']friendCount["']/);

    const requests = [];
    const friend = { friendshipId: 31, username: "Jordan", status: "accepted" };
    const { app, elements } = createApp({
        existingElements: [
            "myFriends", "friendCount", "friendsStatus", "friendForm", "friendIdentity",
            "refreshFriends", "backendStatus"
        ],
        strictElements: true,
        fetch: async (url, options) => {
            requests.push({ url, options });
            return {
                ok: true,
                status: url === "/api/friends" && options.method === "POST" ? 201 : 200,
                json: async () => url === "/api/friends" && options.method !== "POST"
                    ? { friends: [friend] }
                    : { status: "pending" }
            };
        }
    });

    await app.initializeBackendUI();
    assert.equal(requests[0].url, "/api/friends");
    assert.equal(elements.get("myFriends").children[0].textContent, "Jordan · Friend ");
    assert.equal(elements.get("friendCount").textContent, "1");

    elements.get("friendIdentity").value = "sam@example.com";
    const form = elements.get("friendForm");
    await form.handlers.submit({ preventDefault() {}, currentTarget: form });
    const createRequest = requests.find(request => request.options.method === "POST");
    assert.equal(createRequest.url, "/api/friends");
    assert.deepEqual(JSON.parse(createRequest.options.body), { identity: "sam@example.com" });
});

test("dedicated create-event page binds and submits its form through the backend", async () => {
    const html = loadPage("CreateEvent.html");
    const ids = [
        "createEventForm", "eventName", "eventDescription", "eventDate", "eventTime",
        "eventDurationHours", "eventRadius", "eventVenueName", "eventVenueAddress",
        "eventVenueLatitude", "eventVenueLongitude", "chooseVenueOnMap", "backendStatus"
    ];
    for (const id of ids) assert.match(html, new RegExp(`id=["']${id}["']`));
    assert.match(html, /data-require-auth=["']true["']/);
    assert.match(html, /<button type=["']submit["']>Create event<\/button>/i);

    const requests = [];
    const { app, elements } = createApp({
        existingElements: ids,
        strictElements: true,
        fetch: async (url, options) => {
            requests.push({ url, options });
            return { ok: true, status: 201, json: async () => ({ eventId: 42 }) };
        }
    });
    await app.initializeBackendUI();

    const values = {
        eventName: "Campus meetup",
        eventDescription: "After class",
        eventDate: "2026-12-10",
        eventTime: "18:30",
        eventDurationHours: "2",
        eventRadius: "350",
        eventVenueName: "",
        eventVenueAddress: "",
        eventVenueLatitude: "",
        eventVenueLongitude: ""
    };
    for (const [id, value] of Object.entries(values)) elements.get(id).value = value;

    const form = elements.get("createEventForm");
    await form.handlers.submit({ preventDefault() {}, currentTarget: form });

    assert.equal(requests[0].url, "/api/events");
    assert.equal(requests[0].options.method, "POST");
    assert.equal(JSON.parse(requests[0].options.body).eventName, "Campus meetup");
    assert.equal(app.window.location.href, "HomePage.html?eventId=42");
});

test("home selects the event ID returned by the create-event route", async () => {
    const { app } = createApp({
        existingElements: ["eventsList"],
        strictElements: true,
        search: "?eventId=42"
    });
    let selectedEventId = null;
    app.refreshEvents = async eventId => {
        selectedEventId = eventId;
    };

    await app.initializeBackendUI();

    assert.equal(selectedEventId, 42);
});

test("home, events, and friends are separate views while inbox opens over home", () => {
    const { app, elements } = createApp();

    app.showAppTab("friends");
    assert.equal(elements.get("homeView").hidden, true);
    assert.equal(elements.get("eventsView").hidden, true);
    assert.equal(elements.get("friendsView").hidden, false);

    app.showAppTab("notifications");
    assert.equal(elements.get("homeView").hidden, false);
    assert.equal(elements.get("friendsView").hidden, true);
    assert.equal(elements.get("homeInbox").hidden, false);
    app.toggleHomeInbox();
    assert.equal(elements.get("homeInbox").hidden, true);
});

test("map tiles use only tile coordinates and initialization requests no location permission", () => {
    let gpsPermissionRequests = 0;
    const leaflet = createLeafletMock();
    const { app } = createApp({
        leaflet: leaflet.leaflet,
        navigator: {
            geolocation: {
                getCurrentPosition() { gpsPermissionRequests += 1; },
                watchPosition() { gpsPermissionRequests += 1; }
            }
        }
    });

    app.initializeMap();

    assert.equal(leaflet.calls.tileLayer.length, 1);
    assert.equal(
        leaflet.calls.tileLayer[0].url,
        "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
    );
    assert.deepEqual(Object.keys(leaflet.calls.tileLayer[0].options), ["attribution"]);
    assert.equal(gpsPermissionRequests, 0);
});

test("location sharing requests GPS only after the user starts sharing", async () => {
    let gpsPermissionRequests = 0;
    const geolocation = {
        getCurrentPosition(success) {
            gpsPermissionRequests += 1;
            success({ coords: { latitude: 34.2, longitude: -89.5, accuracy: 5 } });
        },
        watchPosition() { return 1; },
        clearWatch() {}
    };
    const { app, elements, run } = createApp({
        navigator: { geolocation },
        fetch: async () => ({ ok: true, status: 200, json: async () => ({}) })
    });
    await run("selectedEventId = 7");
    app.bindHomeForms();

    assert.equal(gpsPermissionRequests, 0);
    await elements.get("startLocationSharing").handlers.click();
    assert.equal(gpsPermissionRequests, 1);
    assert.equal(frontendScript.includes("Notification.requestPermission"), false);
});

test("event creation sends venue coordinates, boundary radius, and duration", async () => {
    const requests = [];
    const { app, elements } = createApp({
        fetch: async (url, options) => {
            requests.push({ url, options });
            return { ok: true, status: 201, json: async () => ({ eventId: 8 }) };
        }
    });
    app.refreshEvents = async () => {};
    app.bindHomeForms();

    const values = {
        eventName: "Campus meetup",
        eventDescription: "After class",
        eventDate: "2026-12-03",
        eventTime: "18:30",
        eventDurationHours: "2",
        eventRadius: "350",
        eventVenueName: "Campus center",
        eventVenueAddress: "123 College Ave",
        eventVenueLatitude: "34.3668",
        eventVenueLongitude: "-89.5192"
    };
    for (const [id, value] of Object.entries(values)) elements.get(id).value = value;

    const form = elements.get("createEventForm");
    await form.handlers.submit({ preventDefault() {}, currentTarget: form });

    assert.equal(requests[0].url, "/api/events");
    const body = JSON.parse(requests[0].options.body);
    assert.equal(body.radiusMeters, 350);
    assert.equal(body.location.name, "Campus center");
    assert.equal(body.location.address, "123 College Ave");
    assert.equal(body.location.latitude, 34.3668);
    assert.equal(body.location.longitude, -89.5192);
    assert.equal(
        Date.parse(body.endsAt) - new Date("2026-12-03T18:30").getTime(),
        2 * 60 * 60 * 1000
    );
});

test("event creation accepts a venue address without manual coordinates", async () => {
    const requests = [];
    const { app, elements } = createApp({
        fetch: async (url, options) => {
            requests.push({ url, options });
            return { ok: true, status: 201, json: async () => ({ eventId: 9 }) };
        }
    });
    app.refreshEvents = async () => {};
    app.bindHomeForms();

    const values = {
        eventName: "Address lookup meetup",
        eventDate: "2026-12-05",
        eventTime: "18:30",
        eventDurationHours: "2",
        eventRadius: "250",
        eventVenueName: "Campus center",
        eventVenueAddress: "University, Oxford, MS"
    };
    for (const [id, value] of Object.entries(values)) elements.get(id).value = value;

    const form = elements.get("createEventForm");
    await form.handlers.submit({ preventDefault() {}, currentTarget: form });

    const body = JSON.parse(requests[0].options.body);
    assert.equal(body.location.name, "Campus center");
    assert.equal(body.location.address, "University, Oxford, MS");
    assert.equal(Object.hasOwn(body.location, "latitude"), false);
    assert.equal(Object.hasOwn(body.location, "longitude"), false);
});

test("finished venue address automatically fills its coordinates", async () => {
    const requests = [];
    const { app, elements } = createApp({
        fetch: async (url, options) => {
            requests.push({ url, options });
            return { ok: true, status: 200, json: async () => ({ latitude: 34.3668, longitude: -89.5192 }) };
        }
    });
    app.bindHomeForms();

    const address = elements.get("eventVenueAddress");
    address.value = "University, Oxford, MS";
    address.handlers.input();
    await address.handlers.change();

    assert.equal(requests[0].url, "/api/geocode");
    assert.deepEqual(JSON.parse(requests[0].options.body), { address: "University, Oxford, MS" });
    assert.equal(elements.get("eventVenueLatitude").value, "34.3668");
    assert.equal(elements.get("eventVenueLongitude").value, "-89.5192");
    assert.match(elements.get("venuePickerStatus").textContent, /coordinates filled/i);
});

test("venue map picker fills the event coordinates", () => {
    const leaflet = createLeafletMock();
    const { app, elements } = createApp({ leaflet: leaflet.leaflet });
    app.bindHomeForms();
    app.initializeMap();
    elements.get("chooseVenueOnMap").handlers.click();
    leaflet.calls.events.click({ latlng: { lat: 34.36681234, lng: -89.51923456 } });

    assert.equal(elements.get("eventVenueLatitude").value, "34.366812");
    assert.equal(elements.get("eventVenueLongitude").value, "-89.519235");
    assert.match(elements.get("venuePickerStatus").textContent, /coordinates selected/i);
});

test("selected event draws its venue and saved radius on the map", () => {
    const leaflet = createLeafletMock();
    const { app, elements } = createApp({ leaflet: leaflet.leaflet });
    app.initializeMap();
    app.loadEventLocations = async () => {};
    app.loadMessages = async () => {};
    app.loadPolls = async () => {};

    app.selectEvent({
        eventId: 42,
        eventName: "Campus meetup",
        role: "host",
        radiusMeters: 350,
        venueLatitude: 34.3668,
        venueLongitude: -89.5192
    });

    assert.equal(JSON.stringify(leaflet.calls.circles[0].coords), JSON.stringify([34.3668, -89.5192]));
    assert.equal(leaflet.calls.circles[0].options.radius, 350);
    assert.equal(JSON.stringify(leaflet.calls.marker[0]), JSON.stringify([34.3668, -89.5192]));
    assert.match(elements.get("eventBoundaryLabel").textContent, /350 m \(1,148 ft\)/);
});

test("frontend location sharing and SOS use the backend event API contract", async () => {
    const requests = [];
    const fetch = async (url, options) => {
        requests.push({ url, options });
        return { ok: true, status: 200, json: async () => ({ recipientCount: 3 }) };
    };
    const geolocation = {
        getCurrentPosition(success) {
            success({ coords: { latitude: 34.2, longitude: -89.5, accuracy: 6.2 } });
        },
        watchPosition() { return 7; },
        clearWatch() {}
    };
    const { run, elements } = createApp({ fetch, navigator: { geolocation }, leaflet: createLeafletMock().leaflet });

    await run("sessionCsrfToken = 'test-csrf'; selectedEventId = 7; await shareEventLocation(7)");
    const sharingRequest = requests.find(request => request.url === "/api/events/7/location-sharing");
    assert.equal(sharingRequest.options.method, "PUT");
    assert.equal(sharingRequest.options.headers["X-CSRF-Token"], "test-csrf");
    assert.deepEqual(JSON.parse(sharingRequest.options.body), { enabled: true });
    const locationRequest = requests.find(request => request.url === "/api/events/7/location");
    assert.deepEqual(JSON.parse(locationRequest.options.body), {
        latitude: 34.2,
        longitude: -89.5,
        accuracyMeters: 6.2
    });

    await run("await stopEventLocationSharing(7)");
    const stopRequest = requests.filter(request => request.url === "/api/events/7/location-sharing").at(-1);
    assert.deepEqual(JSON.parse(stopRequest.options.body), { enabled: false });

    await run("await sendEventSOS()");
    const sosRequest = requests.find(request => request.url === "/api/events/7/sos");
    assert.equal(sosRequest.options.method, "POST");
    assert.deepEqual(JSON.parse(sosRequest.options.body), {});
    assert.equal(elements.get("sosMessage").textContent, "Alert sent to 3 event member(s).");
});

test("profile controls expose fields supported by the profile API", () => {
    const html = loadPage("Profile.html");
    assert.match(html, /id=["']profileForm["']/);
    assert.match(html, /id=["']profileFirstName["']/);
    assert.match(html, /id=["']profileLastName["']/);
    assert.match(html, /id=["']pushNotifications["']/);
    assert.match(html, /name=["']appearance["']/);
    assert.match(frontendScript, /apiRequest\("\/api\/profile"/);
    assert.match(frontendScript, /apiRequest\("\/api\/profile", \{ method: "PUT"/);
});

test("profile consent links are distinct and the preference page loads the saved theme", () => {
    const profile = loadPage("Profile.html");
    const preferences = loadPage("ManageConsent.html");
    const styles = fs.readFileSync(path.join(repositoryRoot, "style.css"), "utf8");

    assert.equal((profile.match(/href=["']ManageConsent\.html["']/g) || []).length, 1);
    assert.equal((profile.match(/href=["']ParentalConsent\.html["']/g) || []).length, 1);
    assert.match(profile, /Manage Consent &amp; Preferences/);
    assert.match(profile, /Parental Consent Information/);
    assert.match(preferences, /href=["']style\.css["']/);
    assert.match(preferences, /href=["']style1\.css["']/);
    assert.match(frontendScript, /applyAppearance\(savedMode\)/);
    assert.match(styles, /\[data-theme="dark"\]/);
});
