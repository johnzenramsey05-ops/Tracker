/* exported login, forgotPassword, changePassword, goToCreateAccount, createAccount, goToLogin, openSearch, closeSearch, sendResetEmail, logout, getLocation, toggleMenu, SOS, cancelSOS, call911, sendEventSOS, refreshEvents, shareEventLocation, stopEventLocationSharing, enterDemoMode */
let sessionCsrfToken = "";
const DEMO_ACTIVE_KEY = "cybertrak-demo-active";
const DEMO_DATA_KEY = "cybertrak-demo-data-v1";
let selectedEventId = null;
let selectedEvent = null;
let locationWatchId = null;
let locationHeartbeatId = null;
let latestPosition = null;
let sendingLocation = false;
const locationSharingEventIds = new Set();

document.addEventListener("DOMContentLoaded", async () => {
    if (document.body.dataset.requireAuth !== "true") {
        return;
    }

    if (localStorage.getItem(DEMO_ACTIVE_KEY) === "true") {
        sessionCsrfToken = "offline-demo";
        document.body.classList.add("is-authenticated");
        const notice = document.getElementById("demoNotice");
        if (notice) notice.hidden = false;
        await initializeBackendUI();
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
        await initializeBackendUI();
    } catch {
        window.location.replace("LoginPage.html");
    }
});

async function apiRequest(path, options = {}) {
    if (localStorage.getItem(DEMO_ACTIVE_KEY) === "true") {
        return demoApiRequest(path, options);
    }
    const method = options.method || "GET";
    const headers = { ...(options.headers || {}) };
    const request = { method, headers, credentials: "same-origin" };
    if (options.body !== undefined) {
        headers["Content-Type"] = "application/json";
        request.body = JSON.stringify(options.body);
    }
    if (method !== "GET" && method !== "HEAD") {
        headers["X-CSRF-Token"] = sessionCsrfToken;
    }
    const response = await fetch(path, request);
    const result = response.status === 204 ? {} : await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(result.error || "The request could not be completed.");
    }
    return result;
}

function demoSeed() {
    return {
        profile: { userId: 1, firstName: "Alex", lastName: "Demo", email: "alex@example.test", username: "alexdemo", phase: "Demo", pushNotificationsEnabled: true, appearance: "system" },
        events: [{ eventId: 101, creatorId: 1, locationId: null, eventName: "CyberTrak Demo Meetup", description: "Sample event for exploring the app offline.", eventDate: "2026-12-03", eventTime: "18:00:00", radiusMeters: 100, status: "active", role: "host", locationSharingEnabled: false }],
        invitations: [{ invitationId: 201, eventId: 102, eventName: "Sample invited event", eventDate: "2026-12-04", eventTime: "17:30:00", invitedBy: "samdemo" }],
        friends: [{ friendshipId: 401, userId: 2, username: "SamDemo", status: "accepted", direction: "outgoing" }, { friendshipId: 402, userId: 3, username: "JordanDemo", status: "pending", direction: "incoming" }],
        notifications: [{ notificationId: 301, eventId: 101, type: "welcome", message: "Welcome to the offline demo.", isRead: false }],
        messages: { 101: [{ messageId: 1, sender: "SamDemo", text: "Welcome to the sample event." }] },
        polls: { 101: [{ pollId: 501, question: "What time works best?", isOpen: true, options: [{ optionId: 701, text: "6 PM", votes: 1 }, { optionId: 702, text: "7 PM", votes: 0 }] }] },
        locations: {}, nextEventId: 103, nextInvitationId: 202, nextFriendId: 403, nextMessageId: 2, nextPollId: 502, nextOptionId: 703, nextNotificationId: 302
    };
}

function readDemoData() {
    try {
        const saved = localStorage.getItem(DEMO_DATA_KEY);
        if (saved) return JSON.parse(saved);
    } catch { /* Replace invalid or unavailable demo state with sample data. */ }
    return demoSeed();
}

function writeDemoData(data) {
    localStorage.setItem(DEMO_DATA_KEY, JSON.stringify(data));
}

function enterDemoMode() {
    if (!localStorage.getItem(DEMO_DATA_KEY)) writeDemoData(demoSeed());
    localStorage.setItem(DEMO_ACTIVE_KEY, "true");
    window.location.href = "HomePage.html";
}

async function demoApiRequest(path, options = {}) {
    const data = readDemoData();
    const method = options.method || "GET";
    const body = options.body || {};
    const eventMatch = path.match(/^\/api\/events\/(\d+)\/(.+)$/);
    const save = result => { writeDemoData(data); return result; };
    if (path === "/api/events" && method === "GET") return { events: data.events };
    if (path === "/api/events" && method === "POST") {
        const eventId = data.nextEventId++;
        data.events.push({ eventId, creatorId: 1, locationId: null, ...body, status: "active", role: "host", locationSharingEnabled: false });
        data.messages[eventId] = [];
        data.polls[eventId] = [];
        return save({ eventId, status: "active" });
    }
    if (path === "/api/event-invitations" && method === "GET") return { invitations: data.invitations };
    let match = path.match(/^\/api\/event-invitations\/(\d+)\/respond$/);
    if (match && method === "POST") {
        const invite = data.invitations.find(item => item.invitationId === Number(match[1]));
        if (invite && body.decision === "accept") data.events.push({ eventId: invite.eventId, eventName: invite.eventName, eventDate: invite.eventDate, eventTime: invite.eventTime, role: "member", status: "active", locationSharingEnabled: false });
        data.invitations = data.invitations.filter(item => item.invitationId !== Number(match[1]));
        return save({ status: body.decision });
    }
    if (path === "/api/friends" && method === "GET") return { friends: data.friends };
    if (path === "/api/friends" && method === "POST") {
        data.friends.push({ friendshipId: data.nextFriendId++, username: String(body.identity || "Demo Friend"), status: "pending", direction: "outgoing" });
        return save({ status: "pending" });
    }
    match = path.match(/^\/api\/friends\/(\d+)(?:\/(respond))?$/);
    if (match && method === "POST" && match[2]) {
        const friend = data.friends.find(item => item.friendshipId === Number(match[1]));
        if (friend) friend.status = body.decision === "accept" ? "accepted" : "declined";
        return save({ status: body.decision });
    }
    if (match && method === "DELETE") { data.friends = data.friends.filter(item => item.friendshipId !== Number(match[1])); return save({ status: "removed" }); }
    if (path.startsWith("/api/notifications") && method === "GET") return { notifications: data.notifications };
    match = path.match(/^\/api\/notifications\/(\d+)\/read$/);
    if (match && method === "PUT") { const note = data.notifications.find(item => item.notificationId === Number(match[1])); if (note) note.isRead = true; return save({ status: "read" }); }
    if (path === "/api/profile" && method === "GET") return { profile: data.profile };
    if (path === "/api/profile" && method === "PUT") { Object.assign(data.profile, body); return save({ profile: data.profile }); }
    if (eventMatch) {
        const eventId = Number(eventMatch[1]);
        const resource = eventMatch[2];
        const event = data.events.find(item => item.eventId === eventId);
        if (!event) throw new Error("That sample event was not found.");
        if (resource === "invitations" && method === "POST") {
            data.invitations.push({ invitationId: data.nextInvitationId++, eventId: eventId + 1000, eventName: `Invitation for ${body.usernameOrEmail}`, eventDate: event.eventDate, eventTime: event.eventTime, invitedBy: "alexdemo" });
            return save({ status: "pending" });
        }
        if (resource === "location-sharing" && method === "PUT") {
            event.locationSharingEnabled = Boolean(body.enabled);
            if (!event.locationSharingEnabled) delete data.locations[eventId];
            return save({ status: event.locationSharingEnabled ? "enabled" : "disabled" });
        }
        if (resource === "location" && method === "PUT") {
            data.locations[eventId] = [{ userId: 1, username: data.profile.username, ...body, connectionStatus: "active" }];
            return save({ status: "updated" });
        }
        if (resource === "locations" && method === "GET") return { locations: data.locations[eventId] || [] };
        if (resource === "messages" && method === "GET") return { messages: data.messages[eventId] || [] };
        if (resource === "messages" && method === "POST") {
            (data.messages[eventId] ||= []).push({ messageId: data.nextMessageId++, sender: data.profile.username, text: String(body.text || "") });
            return save({ status: "sent" });
        }
        if (resource === "polls" && method === "GET") return { polls: data.polls[eventId] || [] };
        if (resource === "polls" && method === "POST") {
            (data.polls[eventId] ||= []).push({ pollId: data.nextPollId++, question: body.question, isOpen: true, options: (body.options || []).map(text => ({ optionId: data.nextOptionId++, text, votes: 0 })) });
            return save({ status: "created" });
        }
        match = resource.match(/^polls\/(\d+)\/vote$/);
        if (match && method === "POST") {
            const poll = (data.polls[eventId] || []).find(item => item.pollId === Number(match[1]));
            const option = poll?.options.find(item => item.optionId === Number(body.optionId));
            if (option) option.votes += 1;
            return save({ status: "voted" });
        }
        if (resource === "sos" && method === "POST") {
            data.notifications.unshift({ notificationId: data.nextNotificationId++, eventId, type: "sos", message: `Demo SOS alert from ${data.profile.username}.`, isRead: false });
            return save({ status: "sent", recipientCount: 2 });
        }
    }
    throw new Error("That action is not available in the offline demo.");
}

function setBackendStatus(message) {
    const status = document.getElementById("backendStatus");
    if (status) status.textContent = message;
}

function appendTextItem(list, text) {
    const item = document.createElement("li");
    item.textContent = text;
    list.appendChild(item);
    return item;
}

async function initializeBackendUI() {
    const homePage = document.getElementById("eventsList");
    if (homePage) {
        bindHomeForms();
        await refreshEvents();
        await Promise.allSettled([loadInvitations(), loadFriends(), loadNotifications()]);
        window.setInterval(() => {
            loadInvitations();
            loadNotifications();
            if (selectedEventId) {
                loadEventLocations(selectedEventId);
                loadMessages(selectedEventId);
            }
        }, 10000);
    }
    if (document.getElementById("pushNotifications")) {
        await initializeProfilePreferences();
    }
}

function bindHomeForms() {
    document.getElementById("refreshBackendData")?.addEventListener("click", async () => {
        await refreshEvents();
        await Promise.allSettled([loadInvitations(), loadFriends(), loadNotifications()]);
    });
    document.getElementById("createEventForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        const button = event.currentTarget.querySelector('button[type="submit"]');
        button.disabled = true;
        try {
            const result = await apiRequest("/api/events", {
                method: "POST",
                body: {
                    eventName: document.getElementById("eventName").value.trim(),
                    description: document.getElementById("eventDescription").value.trim() || null,
                    eventDate: document.getElementById("eventDate").value,
                    eventTime: document.getElementById("eventTime").value,
                    radiusMeters: Number(document.getElementById("eventRadius").value),
                    locationId: null
                }
            });
            event.currentTarget.reset();
            setBackendStatus("Event created.");
            await refreshEvents(result.eventId);
        } catch (error) {
            setBackendStatus(error.message);
        } finally {
            button.disabled = false;
        }
    });
    document.getElementById("inviteForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        if (!selectedEventId) return setBackendStatus("Select an event first.");
        try {
            await apiRequest(`/api/events/${selectedEventId}/invitations`, {
                method: "POST",
                body: { usernameOrEmail: document.getElementById("inviteIdentity").value.trim() }
            });
            event.currentTarget.reset();
            setBackendStatus("Invitation sent.");
        } catch (error) {
            setBackendStatus(error.message);
        }
    });
    document.getElementById("messageForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        if (!selectedEventId) return setBackendStatus("Select an event first.");
        try {
            await apiRequest(`/api/events/${selectedEventId}/messages`, {
                method: "POST", body: { text: document.getElementById("messageText").value }
            });
            event.currentTarget.reset();
            await loadMessages(selectedEventId);
        } catch (error) {
            setBackendStatus(error.message);
        }
    });
    document.getElementById("pollForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        if (!selectedEventId) return setBackendStatus("Select an event first.");
        const options = document.getElementById("pollOptions").value.split(/\r?\n/).map(value => value.trim()).filter(Boolean);
        try {
            await apiRequest(`/api/events/${selectedEventId}/polls`, {
                method: "POST",
                body: { question: document.getElementById("pollQuestion").value.trim(), options }
            });
            event.currentTarget.reset();
            await loadPolls(selectedEventId);
        } catch (error) {
            setBackendStatus(error.message);
        }
    });
    document.getElementById("friendForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        try {
            await apiRequest("/api/friends", {
                method: "POST", body: { identity: document.getElementById("friendIdentity").value.trim() }
            });
            event.currentTarget.reset();
            setBackendStatus("Friend request sent.");
            await loadFriends();
        } catch (error) {
            setBackendStatus(error.message);
        }
    });
    document.getElementById("startLocationSharing")?.addEventListener("click", () => {
        if (selectedEventId) shareEventLocation(selectedEventId);
    });
    document.getElementById("stopLocationSharing")?.addEventListener("click", () => {
        if (selectedEventId) stopEventLocationSharing(selectedEventId);
    });
}

async function refreshEvents(selectEventId = null) {
    try {
        const result = await apiRequest("/api/events");
        const list = document.getElementById("eventsList");
        if (!list) return;
        list.replaceChildren();
        const events = result.events || [];
        if (events.length === 0) {
            appendTextItem(list, "No active events yet. Create one or accept an invitation.");
            selectedEventId = null;
            selectedEvent = null;
            document.getElementById("activeEventTools").hidden = true;
            return;
        }
        events.forEach(event => {
            const item = document.createElement("li");
            const button = document.createElement("button");
            button.type = "button";
            button.textContent = `${event.eventName} · ${event.eventDate} ${event.eventTime}`;
            button.addEventListener("click", () => selectEvent(event));
            item.appendChild(button);
            list.appendChild(item);
        });
        const chosen = events.find(event => event.eventId === (selectEventId || selectedEventId)) || events[0];
        selectEvent(chosen);
        setBackendStatus(`${events.length} active event${events.length === 1 ? "" : "s"} loaded.`);
    } catch (error) {
        setBackendStatus(error.message);
    }
}

function selectEvent(event) {
    selectedEvent = event;
    selectedEventId = event.eventId;
    document.getElementById("activeEventTools").hidden = false;
    document.getElementById("activeEventTitle").textContent = event.eventName;
    document.getElementById("inviteForm").hidden = event.role !== "host";
    updateLocationSharingButtons(Boolean(event.locationSharingEnabled) || locationSharingEventIds.has(event.eventId));
    loadEventLocations(event.eventId);
    loadMessages(event.eventId);
    loadPolls(event.eventId);
}

function updateLocationSharingButtons(enabled) {
    const start = document.getElementById("startLocationSharing");
    const stop = document.getElementById("stopLocationSharing");
    if (start) start.hidden = enabled;
    if (stop) stop.hidden = !enabled;
}

function browserPosition() {
    return new Promise((resolve, reject) => {
        if (!navigator.geolocation) return reject(new Error("Geolocation is not supported."));
        navigator.geolocation.getCurrentPosition(resolve, error => reject(new Error(locationErrorText(error))), {
            enableHighAccuracy: true, maximumAge: 0, timeout: 10000
        });
    });
}

async function shareEventLocation(eventId) {
    try {
        const position = await browserPosition();
        latestPosition = position;
        showPosition(position);
        await apiRequest(`/api/events/${eventId}/location-sharing`, { method: "PUT", body: { enabled: true } });
        locationSharingEventIds.add(eventId);
        await publishPosition(position);
        if (selectedEventId === eventId) updateLocationSharingButtons(true);
        startLocationWatch();
        setBackendStatus("Location sharing is on for this event. You can stop it at any time.");
        if (selectedEvent) selectedEvent.locationSharingEnabled = true;
    } catch (error) {
        setBackendStatus(error.message);
    }
}

function startLocationWatch() {
    if (!navigator.geolocation || locationWatchId !== null) return;
    locationWatchId = navigator.geolocation.watchPosition(position => {
        latestPosition = position;
        showPosition(position);
        publishPosition(position);
    }, error => {
        const message = document.getElementById("locationMessage");
        if (message) message.textContent = locationErrorText(error);
    }, { enableHighAccuracy: true, maximumAge: 3000, timeout: 10000 });
    locationHeartbeatId = window.setInterval(async () => {
        if (!locationSharingEventIds.size || sendingLocation) return;
        try {
            const position = await browserPosition();
            latestPosition = position;
            await publishPosition(position);
        } catch (error) {
            const message = document.getElementById("locationMessage");
            if (message) message.textContent = error.message;
        }
    }, 8000);
}

async function publishPosition(position) {
    if (sendingLocation || !position?.coords) return;
    sendingLocation = true;
    try {
        const { latitude, longitude, accuracy } = position.coords;
        for (const eventId of locationSharingEventIds) {
            await apiRequest(`/api/events/${eventId}/location`, {
                method: "PUT", body: { latitude, longitude, accuracyMeters: accuracy }
            });
        }
    } catch (error) {
        const message = document.getElementById("locationMessage");
        if (message) message.textContent = error.message;
    } finally {
        sendingLocation = false;
    }
}

async function stopEventLocationSharing(eventId) {
    try {
        await apiRequest(`/api/events/${eventId}/location-sharing`, { method: "PUT", body: { enabled: false } });
        locationSharingEventIds.delete(eventId);
        if (selectedEventId === eventId) updateLocationSharingButtons(false);
        if (selectedEvent) selectedEvent.locationSharingEnabled = false;
        const message = document.getElementById("locationMessage");
        if (message) message.textContent = "Location sharing stopped for this event.";
        if (!locationSharingEventIds.size) {
            if (locationWatchId !== null) navigator.geolocation.clearWatch(locationWatchId);
            if (locationHeartbeatId !== null) window.clearInterval(locationHeartbeatId);
            locationWatchId = null;
            locationHeartbeatId = null;
        }
        if (selectedEventId === eventId) loadEventLocations(eventId);
    } catch (error) {
        setBackendStatus(error.message);
    }
}

async function loadEventLocations(eventId) {
    try {
        const result = await apiRequest(`/api/events/${eventId}/locations`);
        const list = document.getElementById("memberLocations");
        if (!list || selectedEventId !== eventId) return;
        list.replaceChildren();
        (result.locations || []).forEach(location => {
            appendTextItem(list, `${location.username}: ${location.latitude}, ${location.longitude} · ${location.connectionStatus}`);
        });
        if (!result.locations?.length) appendTextItem(list, "No members are sharing a location yet.");
    } catch (error) {
        setBackendStatus(error.message);
    }
}

async function loadInvitations() {
    try {
        const result = await apiRequest("/api/event-invitations");
        const list = document.getElementById("eventInvitations");
        if (!list) return;
        list.replaceChildren();
        for (const invite of result.invitations || []) {
            const item = appendTextItem(list, `${invite.eventName} · invited by ${invite.invitedBy} `);
            for (const decision of ["accept", "decline"]) {
                const button = document.createElement("button");
                button.type = "button";
                button.textContent = decision === "accept" ? "Accept" : "Decline";
                button.addEventListener("click", async () => {
                    try {
                        await apiRequest(`/api/event-invitations/${invite.invitationId}/respond`, {
                            method: "POST", body: { decision }
                        });
                        await loadInvitations();
                        if (decision === "accept") await refreshEvents(invite.eventId);
                    } catch (error) { setBackendStatus(error.message); }
                });
                item.appendChild(button);
            }
        }
        if (!(result.invitations || []).length) appendTextItem(list, "No pending invitations.");
    } catch (error) { setBackendStatus(error.message); }
}

async function loadFriends() {
    try {
        const result = await apiRequest("/api/friends");
        const list = document.getElementById("friendsList");
        if (!list) return;
        list.replaceChildren();
        for (const friend of result.friends || []) {
            const item = appendTextItem(list, `${friend.username} · ${friend.status} (${friend.direction}) `);
            if (friend.status === "pending" && friend.direction === "incoming") {
                for (const decision of ["accept", "decline"]) {
                    const button = document.createElement("button");
                    button.type = "button";
                    button.textContent = decision === "accept" ? "Accept" : "Decline";
                    button.addEventListener("click", async () => {
                        try {
                            await apiRequest(`/api/friends/${friend.friendshipId}/respond`, { method: "POST", body: { decision } });
                            await loadFriends();
                        } catch (error) { setBackendStatus(error.message); }
                    });
                    item.appendChild(button);
                }
            } else {
                const remove = document.createElement("button");
                remove.type = "button";
                remove.textContent = "Remove";
                remove.addEventListener("click", async () => {
                    try {
                        await apiRequest(`/api/friends/${friend.friendshipId}`, { method: "DELETE" });
                        await loadFriends();
                    } catch (error) { setBackendStatus(error.message); }
                });
                item.appendChild(remove);
            }
        }
        if (!(result.friends || []).length) appendTextItem(list, "No friends or requests yet.");
    } catch (error) { setBackendStatus(error.message); }
}

async function loadMessages(eventId) {
    try {
        const result = await apiRequest(`/api/events/${eventId}/messages`);
        const list = document.getElementById("eventMessages");
        if (!list || selectedEventId !== eventId) return;
        list.replaceChildren();
        for (const message of result.messages || []) appendTextItem(list, `${message.sender}: ${message.text}`);
    } catch (error) { setBackendStatus(error.message); }
}

async function loadPolls(eventId) {
    try {
        const result = await apiRequest(`/api/events/${eventId}/polls`);
        const container = document.getElementById("eventPolls");
        if (!container || selectedEventId !== eventId) return;
        container.replaceChildren();
        for (const poll of result.polls || []) {
            const section = document.createElement("section");
            const heading = document.createElement("h4");
            heading.textContent = poll.question;
            section.appendChild(heading);
            for (const option of poll.options) {
                const button = document.createElement("button");
                button.type = "button";
                button.textContent = `${option.text} (${option.votes})`;
                button.disabled = !poll.isOpen;
                button.addEventListener("click", async () => {
                    try {
                        await apiRequest(`/api/events/${eventId}/polls/${poll.pollId}/vote`, {
                            method: "POST", body: { optionId: option.optionId }
                        });
                        await loadPolls(eventId);
                    } catch (error) { setBackendStatus(error.message); }
                });
                section.appendChild(button);
            }
            container.appendChild(section);
        }
    } catch (error) { setBackendStatus(error.message); }
}

async function loadNotifications() {
    try {
        const result = await apiRequest("/api/notifications?limit=20");
        const list = document.getElementById("notificationsList");
        if (!list) return;
        list.replaceChildren();
        for (const notification of result.notifications || []) {
            const item = appendTextItem(list, `${notification.isRead ? "" : "New: "}${notification.message} `);
            if (!notification.isRead) {
                const button = document.createElement("button");
                button.type = "button";
                button.textContent = "Mark read";
                button.addEventListener("click", async () => {
                    try {
                        await apiRequest(`/api/notifications/${notification.notificationId}/read`, { method: "PUT", body: {} });
                        await loadNotifications();
                    } catch (error) { setBackendStatus(error.message); }
                });
                item.appendChild(button);
            }
        }
        if (!(result.notifications || []).length) appendTextItem(list, "No notifications.");
    } catch (error) { setBackendStatus(error.message); }
}

async function initializeProfilePreferences() {
    try {
        const result = await apiRequest("/api/profile");
        const profile = result.profile;
        const name = document.querySelector(".profile-info h2");
        if (name) name.textContent = `${profile.firstName} ${profile.lastName}`;
        document.getElementById("profileFirstName").value = profile.firstName;
        document.getElementById("profileLastName").value = profile.lastName;
        const pushToggle = document.getElementById("pushNotifications");
        pushToggle.checked = profile.pushNotificationsEnabled;
        const savedAppearance = profile.appearance === "automatic" ? "auto" : profile.appearance;
        localStorage.setItem("appearance", savedAppearance);
        const input = document.querySelector(`input[name="appearance"][value="${profile.appearance}"]`);
        if (input) input.checked = true;
        applyAppearance(savedAppearance);
        pushToggle.addEventListener("change", () => saveProfile({ pushNotificationsEnabled: pushToggle.checked }));
        document.getElementById("profileForm")?.addEventListener("submit", async event => {
            event.preventDefault();
            const firstName = document.getElementById("profileFirstName").value.trim();
            const lastName = document.getElementById("profileLastName").value.trim();
            await saveProfile({ firstName, lastName });
            if (name) name.textContent = `${firstName} ${lastName}`;
        });
    } catch (error) {
        const status = document.getElementById("profileStatus");
        if (status) status.textContent = error.message;
    }
}

async function saveProfile(changes) {
    try {
        await apiRequest("/api/profile", { method: "PUT", body: changes });
        const status = document.getElementById("profileStatus");
        if (status) status.textContent = "Preference saved.";
    } catch (error) {
        const status = document.getElementById("profileStatus");
        if (status) status.textContent = error.message;
    }
}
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
    } catch {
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
    } catch {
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
    const sendButton = document.getElementById("sendSOSButton");
    const sosMessage = document.getElementById("sosMessage");
    if (sendButton) sendButton.disabled = true;
    if (sosMessage) sosMessage.textContent = "";
    clearInterval(sosTimer);

    sosTimer = setInterval(function() {
        countdownTime--;

        document.getElementById("countdown").textContent = countdownTime;

        if (countdownTime <= 0) {
            clearInterval(sosTimer);

            document.getElementById("countdown").textContent = "Need help?";
            if (sendButton) sendButton.disabled = false;
        }
    }, 1000);
}
async function sendEventSOS() {
    const message = document.getElementById("sosMessage");
    const button = document.getElementById("sendSOSButton");
    if (!selectedEventId) {
        if (message) message.textContent = "Select an active event before sending an alert.";
        return;
    }
    if (button) button.disabled = true;
    try {
        const result = await apiRequest(`/api/events/${selectedEventId}/sos`, { method: "POST", body: {} });
        if (message) message.textContent = `Alert sent to ${result.recipientCount} event member(s).`;
    } catch (error) {
        if (message) message.textContent = error.message;
        if (button) button.disabled = false;
    }
}
//cancel sos
function cancelSOS() {
    clearInterval(sosTimer);
    document.getElementById("sosPopup").style.display = "none";
    const sendButton = document.getElementById("sendSOSButton");
    if (sendButton) sendButton.disabled = true;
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

    } else if (mode === "auto" || mode === "automatic") {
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

        const normalizedMode = selectedMode === "automatic" ? "auto" : selectedMode;
        localStorage.setItem("appearance", normalizedMode);
        applyAppearance(normalizedMode);
        if (document.getElementById("pushNotifications")) {
            saveProfile({ appearance: selectedMode });
        }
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
        ["auto", "automatic"].includes(localStorage.getItem("appearance"))
    ) {
        updateAutoTheme();
    }
});

async function logout(event) {
    if (event) {
        event.preventDefault();
    }

    if (localStorage.getItem(DEMO_ACTIVE_KEY) === "true") {
        localStorage.removeItem(DEMO_ACTIVE_KEY);
        window.location.replace("LoginPage.html");
        return;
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
    } catch {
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
