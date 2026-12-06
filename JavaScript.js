/* exported login, forgotPassword, changePassword, goToCreateAccount, createAccount, goToLogin, openSearch, closeSearch, sendResetEmail, logout, getLocation, toggleMenu, showAppTab, SOS, cancelSOS, call911, sendEventSOS, refreshEvents, shareEventLocation, stopEventLocationSharing, enterDemoMode */
let sessionCsrfToken = "";
let selectedEventId = null;
let selectedEvent = null;
let locationWatchId = null;
let locationHeartbeatId = null;
let sendingLocation = false;
const locationSharingEventIds = new Set();
let currentUserId = null;
let ownMarker = null;
let eventVenueMarker = null;
let eventRadiusCircle = null;
let venuePickerActive = false;
let venueGeocodingRequestId = 0;
let lastGeocodedVenueAddress = "";
let selectedMapEventId = null;
let hasFittedMapForSelectedEvent = false;
const eventMemberMarkers = new Map();
const eventMemberColors = new Map();
const memberMarkerPalette = [
    "#d62828", "#1d4ed8", "#15803d", "#9333ea", "#c2410c", "#0f766e",
    "#be185d", "#4d7c0f", "#6d28d9", "#0369a1", "#a16207", "#475569"
];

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
        currentUserId = result.user?.userId ?? null;
        document.body.classList.add("is-authenticated");
        await initializeBackendUI();
    } catch {
        window.location.replace("LoginPage.html");
    }
});

document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("forgotPasswordForm")?.addEventListener("submit", event => {
        event.preventDefault();
        sendResetEmail();
    });
    document.getElementById("resetPasswordForm")?.addEventListener("submit", event => {
        event.preventDefault();
        completePasswordReset();
    });
});

async function apiRequest(path, options = {}) {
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
        const message = Array.isArray(result.errors)
            ? result.errors.join(" ")
            : result.error || "The request could not be completed.";
        throw new Error(message);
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
    const deleteEventMatch = path.match(/^\/api\/events\/(\d+)$/);
    if (deleteEventMatch && method === "DELETE") {
        const eventId = Number(deleteEventMatch[1]);
        data.events = data.events.filter(item => item.eventId !== eventId);
        data.invitations = data.invitations.filter(item => item.eventId !== eventId);
        delete data.messages[eventId];
        delete data.polls[eventId];
        delete data.locations[eventId];
        return save({ status: "cancelled", eventId });
    }
    const leaveEventMatch = path.match(/^\/api\/events\/(\d+)\/leave$/);
    if (leaveEventMatch && method === "POST") {
        const eventId = Number(leaveEventMatch[1]);
        data.events = data.events.filter(item => item.eventId !== eventId);
        delete data.locations[eventId];
        return save({ status: "left", eventId });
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
        initializeMap();
        await refreshEvents();
        if (window.location.hash === "#sos") {
            window.history?.replaceState?.(null, "", "HomePage.html");
            SOS();
        }
        await Promise.allSettled([loadInvitations(), loadFriends(), loadNotifications()]);
        startNotificationPolling();
        window.setInterval(() => {
            refreshEvents(selectedEventId);
            loadInvitations();
            loadFriends();
        }, 10000);
    }
    if (document.getElementById("pushNotifications")) {
        await initializeProfilePreferences();
    }
}

// Periodically refreshes notifications while the authenticated app is open.
function startNotificationPolling() {
    return window.setInterval(loadNotifications, 3000);
}

// Switches between the home, events, friends, and related app views.
function showAppTab(tabName) {
    if (tabName === "notifications") {
        toggleHomeInbox(true);
        return;
    }
    const tabs = {
        home: "homeView",
        events: "eventsView",
        friends: "friendsView"
    };
    if (!Object.hasOwn(tabs, tabName)) return;
    Object.entries(tabs).forEach(([name, elementId]) => {
        const tab = document.getElementById(elementId);
        if (tab) tab.hidden = name !== tabName;
    });
    const inbox = document.getElementById("homeInbox");
    if (inbox) inbox.hidden = true;
    const menuOptions = document.getElementById("menuOptions");
    if (menuOptions) menuOptions.style.display = "none";
    if (typeof window.scrollTo === "function") window.scrollTo({ top: 0, behavior: "smooth" });
}

function toggleHomeInbox(forceOpen) {
    const inbox = document.getElementById("homeInbox");
    if (!inbox) return;
    const shouldOpen = typeof forceOpen === "boolean" ? forceOpen : inbox.hidden;
    showAppTab("home");
    inbox.hidden = !shouldOpen;
    if (!inbox.hidden) {
        loadInvitations();
        loadFriends();
        loadNotifications();
    }
}

// Connects forms and buttons to their backend request handlers.
function bindHomeForms() {
    const addressInput = document.getElementById("eventVenueAddress");
    addressInput?.addEventListener("input", () => {
        const address = addressInput.value.trim();
        if (address !== lastGeocodedVenueAddress) {
            venueGeocodingRequestId += 1;
            lastGeocodedVenueAddress = "";
            document.getElementById("eventVenueLatitude").value = "";
            document.getElementById("eventVenueLongitude").value = "";
            const status = document.getElementById("venuePickerStatus");
            if (status) status.textContent = address ? "Finish entering the address to look up its coordinates." : "";
        }
    });
    addressInput?.addEventListener("change", async () => {
        const address = addressInput.value.trim();
        if (!address || address === lastGeocodedVenueAddress) return;
        const requestId = ++venueGeocodingRequestId;
        const status = document.getElementById("venuePickerStatus");        
        if (status) status.textContent = "Looking up venue address...";
        try {
            const coordinates = await apiRequest("/api/geocode", {
                method: "POST",
                body: { address }
            });
            if (requestId !== venueGeocodingRequestId || addressInput.value.trim() !== address) return;
            document.getElementById("eventVenueLatitude").value = String(coordinates.latitude);
            document.getElementById("eventVenueLongitude").value = String(coordinates.longitude);
            lastGeocodedVenueAddress = address;
            if (status) status.textContent = `Coordinates filled: ${coordinates.latitude}, ${coordinates.longitude}`;
        } catch (error) {
            if (requestId === venueGeocodingRequestId && status) status.textContent = error.message;
        }
    });
    document.getElementById("refreshBackendData")?.addEventListener("click", async () => {
        await refreshEvents();
        await Promise.allSettled([loadInvitations(), loadFriends(), loadNotifications()]);
    });
    document.getElementById("createEventForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        const form = event.currentTarget;
        const button = form.querySelector('button[type="submit"]');
        button.disabled = true;
        setBackendStatus("Creating event...");
        try {
            const eventDate = document.getElementById("eventDate").value;
            const eventTime = document.getElementById("eventTime").value;
            const durationHours = Number(document.getElementById("eventDurationHours").value);
            const eventStart = new Date(`${eventDate}T${eventTime}`);
            const venueName = document.getElementById("eventVenueName").value.trim();
            const venueAddress = document.getElementById("eventVenueAddress").value.trim();
            const latitudeText = document.getElementById("eventVenueLatitude").value.trim();
            const longitudeText = document.getElementById("eventVenueLongitude").value.trim();
            const hasVenueInput = venueName || venueAddress || latitudeText || longitudeText;
            const hasLatitude = latitudeText !== "";
            const hasLongitude = longitudeText !== "";
            if (!Number.isFinite(durationHours) || durationHours < 0.5 || durationHours > 72) {
                throw new Error("Event duration must be between 0.5 and 72 hours.");
            }
            if (!Number.isFinite(eventStart.getTime())) {
                throw new Error("Enter a valid event date and time.");
            }
            let location = null;
            if (hasVenueInput) {
                if (!venueName) {
                    throw new Error("Enter a venue name.");
                }
                if (hasLatitude !== hasLongitude) {
                    throw new Error("Enter both coordinates or leave both blank to look up the address.");
                }
                if (!hasLatitude && !venueAddress) {
                    throw new Error("Enter a venue address or choose its coordinates on the map.");
                }
                location = {
                    name: venueName,
                    address: venueAddress || null
                };
                if (hasLatitude && hasLongitude) {
                    location.latitude = Number(latitudeText);
                    location.longitude = Number(longitudeText);
                }
                setBackendStatus(!hasLatitude && venueAddress
                    ? "Finding the venue address and creating the event..."
                    : "Creating event...");
            }
            const result = await apiRequest("/api/events", {
                method: "POST",
                body: {
                    eventName: document.getElementById("eventName").value.trim(),
                    description: document.getElementById("eventDescription").value.trim() || null,
                    eventDate,
                    eventTime,
                    endsAt: new Date(eventStart.getTime() + durationHours * 60 * 60 * 1000).toISOString(),
                    radiusMeters: Number(document.getElementById("eventRadius").value),
                    location
                }
            });
            form.reset();
            lastGeocodedVenueAddress = "";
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
        const form = event.currentTarget;
        try {
            await apiRequest(`/api/events/${selectedEventId}/invitations`, {
                method: "POST",
                body: { usernameOrEmail: document.getElementById("inviteIdentity").value.trim() }
            });
            form.reset();
            setBackendStatus("Invitation sent.");
        } catch (error) {
            setBackendStatus(error.message);
        }
    });
    document.getElementById("messageForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        if (!selectedEventId) return setBackendStatus("Select an event first.");
        const form = event.currentTarget;
        try {
            await apiRequest(`/api/events/${selectedEventId}/messages`, {
                method: "POST", body: { text: document.getElementById("messageText").value }
            });
            form.reset();
            await loadMessages(selectedEventId);
        } catch (error) {
            setBackendStatus(error.message);
        }
    });
    document.getElementById("pollForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        if (!selectedEventId) return setBackendStatus("Select an event first.");
        const form = event.currentTarget;
        const options = document.getElementById("pollOptions").value.split(/\r?\n/).map(value => value.trim()).filter(Boolean);
        try {
            await apiRequest(`/api/events/${selectedEventId}/polls`, {
                method: "POST",
                body: { question: document.getElementById("pollQuestion").value.trim(), options }
            });
            form.reset();
            await loadPolls(selectedEventId);
        } catch (error) {
            setBackendStatus(error.message);
        }
    });
    document.getElementById("friendForm")?.addEventListener("submit", async event => {
        event.preventDefault();
        const form = event.currentTarget;
        const button = form.querySelector('button[type="submit"]');
        button.disabled = true;
        setFriendsStatus("Sending friend request...");
        try {
            const result = await apiRequest("/api/friends", {
                method: "POST", body: { identity: document.getElementById("friendIdentity").value.trim() }
            });
            form.reset();
            setFriendsStatus(result.status === "incoming_pending"
                ? "They already sent you a request. Accept it below."
                : "Friend request sent.");
            await loadFriends();
        } catch (error) {
            setFriendsStatus(error.message);
        } finally {
            button.disabled = false;
        }
    });
    document.getElementById("refreshFriends")?.addEventListener("click", loadFriends);
    document.getElementById("chooseVenueOnMap")?.addEventListener("click", () => {
        const status = document.getElementById("venuePickerStatus");
        if (!map || typeof map.on !== "function") {
            if (status) status.textContent = "The map is not ready. Enter the venue coordinates manually.";
            return;
        }
        venuePickerActive = true;
        if (status) status.textContent = "Click the venue on the map to set its coordinates.";
        showAppTab("home");
    });
    document.getElementById("startLocationSharing")?.addEventListener("click", () => {
        if (selectedEventId) shareEventLocation(selectedEventId);
    });
    document.getElementById("stopLocationSharing")?.addEventListener("click", () => {
        if (selectedEventId) stopEventLocationSharing(selectedEventId);
    });
    document.getElementById("deleteEventButton")?.addEventListener("click", async () => {
        if (!selectedEventId || selectedEvent?.role !== "host") return;
        if (!window.confirm("Delete this party? Members will be removed, pending invitations revoked, and shared locations cleared.")) return;
        const deletedEventId = selectedEventId;
        try {
            await apiRequest(`/api/events/${deletedEventId}`, { method: "DELETE" });
            stopLocalLocationTracking(deletedEventId);
            selectedEventId = null;
            selectedEvent = null;
            await refreshEvents();
            setBackendStatus("Party deleted.");
        } catch (error) {
            setBackendStatus(error.message);
        }
    });
    document.getElementById("leaveEventButton")?.addEventListener("click", leaveSelectedEvent);
}

// Leaves the selected event and removes it from the visible event list.
async function leaveSelectedEvent() {
    if (!selectedEventId || selectedEvent?.role === "host") return;
    const leavingEventId = selectedEventId;
    const button = document.getElementById("leaveEventButton");
    if (button) button.disabled = true;
    try {
        await apiRequest(`/api/events/${leavingEventId}/leave`, { method: "POST", body: {} });
        stopLocalLocationTracking(leavingEventId);
        selectedEventId = null;
        selectedEvent = null;
        await refreshEvents();
        setBackendStatus("You left the party.");
    } catch (error) {
        setBackendStatus(error.message);
    } finally {
        if (button) button.disabled = false;
    }
}

// Refreshes the event list from the backend.
async function refreshEvents(selectEventId = null) {
    try {
        const result = await apiRequest("/api/events");
        const list = document.getElementById("eventsList");
        if (!list) return;
        const previouslySelectedEventId = selectedEventId;
        list.replaceChildren();
        const events = result.events || [];
        const selectedPartyClosed = previouslySelectedEventId !== null
            && !events.some(event => event.eventId === previouslySelectedEventId);
        if (selectedPartyClosed) stopLocalLocationTracking(previouslySelectedEventId);
        if (events.length === 0) {
            appendTextItem(list, "No active events yet. Create one or accept an invitation.");
            selectedEventId = null;
            selectedEvent = null;
            selectedMapEventId = null;
            hasFittedMapForSelectedEvent = false;
            clearEventVenueLayers();
            clearEventMemberMarkers();
            eventMemberColors.clear();
            document.getElementById("activeEventTools").hidden = true;
            if (previouslySelectedEventId !== null) {
                setBackendStatus("The selected party is no longer active.");
            }
            return;
        }
        events.forEach(event => {
            const item = document.createElement("li");
            const button = document.createElement("button");
            button.type = "button";
            button.className = "event-card-button";
            button.textContent = `${event.eventName}\n${event.eventDate} · ${event.eventTime}`;
            button.addEventListener("click", () => selectEvent(event));
            item.appendChild(button);
            list.appendChild(item);
        });
        const chosen = events.find(event => event.eventId === (selectEventId || selectedEventId)) || events[0];
        selectEvent(chosen);
        if (selectedPartyClosed) {
            setBackendStatus("The selected party is no longer active.");
        } else {
            setBackendStatus(`${events.length} active event${events.length === 1 ? "" : "s"} loaded.`);
        }
    } catch (error) {
        setBackendStatus(error.message);
    }
}

// Sets the active event and refreshes its map and event tools.
function selectEvent(event) {
    if (selectedMapEventId !== event.eventId) {
        clearEventMemberMarkers();
        eventMemberColors.clear();
        selectedMapEventId = event.eventId;
        hasFittedMapForSelectedEvent = false;
        drawEventVenueBoundary(event);
    }
    selectedEvent = event;
    selectedEventId = event.eventId;
    document.getElementById("activeEventTools").hidden = false;
    document.getElementById("activeEventTitle").textContent = event.eventName;
    document.getElementById("inviteForm").hidden = event.role !== "host";
    document.getElementById("deleteEventButton").hidden = event.role !== "host";
    document.getElementById("leaveEventButton").hidden = event.role === "host";
    // A saved server preference survives reloads, but the browser location
    // watch does not. Require a click before this tab resumes sharing.
    updateLocationSharingButtons(locationSharingEventIds.has(event.eventId));
    loadEventLocations(event.eventId);
    loadMessages(event.eventId);
    loadPolls(event.eventId);
}

// Keeps location-sharing controls aligned with the current sharing state.
function updateLocationSharingButtons(enabled) {
    const start = document.getElementById("startLocationSharing");
    const stop = document.getElementById("stopLocationSharing");
    if (start) start.hidden = enabled;
    if (stop) stop.hidden = !enabled;
}

// Gets a single browser geolocation reading as a promise.
function browserPosition() {
    return new Promise((resolve, reject) => {
        if (window.isSecureContext === false) {
            return reject(new Error("Location sharing requires HTTPS. Localhost is supported for development."));
        }
        if (!navigator.geolocation) return reject(new Error("Geolocation is not supported."));
        navigator.geolocation.getCurrentPosition(resolve, error => reject(new Error(locationErrorText(error))), {
            enableHighAccuracy: true, maximumAge: 0, timeout: 10000
        });
    });
}

// Opts into sharing the current location with the selected event.
// Obtains location consent and begins sharing the user's position with one event.
async function shareEventLocation(eventId) {
    try {
        const position = await browserPosition();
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

// Starts and maintains opted-in location sharing for the selected event.
function startLocationWatch() {
    if (!navigator.geolocation || locationWatchId !== null) return;
    locationWatchId = navigator.geolocation.watchPosition(position => {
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
            await publishPosition(position);
        } catch (error) {
            const message = document.getElementById("locationMessage");
            if (message) message.textContent = error.message;
        }
    }, 8000);
}

// Sends a validated browser position to the backend for the active event.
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

// Opts out of event location sharing and stops local tracking.
// Turns off server-side sharing and stops the matching browser location watch.
async function stopEventLocationSharing(eventId) {
    try {
        await apiRequest(`/api/events/${eventId}/location-sharing`, { method: "PUT", body: { enabled: false } });
        stopLocalLocationTracking(eventId);
        if (selectedEventId === eventId) updateLocationSharingButtons(false);
        if (selectedEvent) selectedEvent.locationSharingEnabled = false;
        const message = document.getElementById("locationMessage");
        if (message) message.textContent = "Location sharing stopped for this event.";
        if (selectedEventId === eventId) loadEventLocations(eventId);
    } catch (error) {
        setBackendStatus(error.message);
    }
}

// Stops the browser watch and heartbeat associated with an event.
function stopLocalLocationTracking(eventId) {
    locationSharingEventIds.delete(eventId);
    if (!locationSharingEventIds.size) {
        if (locationWatchId !== null) navigator.geolocation?.clearWatch?.(locationWatchId);
        if (locationHeartbeatId !== null) window.clearInterval(locationHeartbeatId);
        locationWatchId = null;
        locationHeartbeatId = null;
        if (ownMarker) map?.removeLayer(ownMarker);
        ownMarker = null;
    }
}

// Fetches and renders locations shared by active event members.
// Retrieves current member positions and refreshes their map markers.
async function loadEventLocations(eventId) {
    try {
        const result = await apiRequest(`/api/events/${eventId}/locations`);
        const list = document.getElementById("memberLocations");
        if (!list || selectedEventId !== eventId) return;
        list.replaceChildren();
        const locations = result.locations || [];
        const visibleUsers = new Set();
        locations.forEach(location => {
            const userId = String(location.userId);
            visibleUsers.add(userId);
            if (location.userId === currentUserId && ownMarker) {
                ownMarker.setLatLng([location.latitude, location.longitude]);
            } else {
                upsertEventMemberMarker(location);
            }
        const state = location.connectionStatus === "active"
            ? "sharing live"
            : `last updated ${locationAgeText(location.recordedAt)} ago`;
            const item = document.createElement("li");
            const button = document.createElement("button");
            const swatch = document.createElement("span");
            button.type = "button";
            button.className = "member-location-button";
            button.textContent = `${location.username} · ${state}`;
            swatch.className = "member-location-swatch";
            swatch.style.setProperty("--member-marker-color", memberColorFor(userId));
            swatch.setAttribute("aria-hidden", "true");
            button.prepend(swatch);
            button.addEventListener("click", () => focusEventMember(location));
            item.appendChild(button);
            list.appendChild(item);
        });
        for (const [userId, memberMarker] of eventMemberMarkers) {
            if (!visibleUsers.has(userId)) {
                map?.removeLayer(memberMarker);
                eventMemberMarkers.delete(userId);
            }
        }
        if (locations.length === 0) appendTextItem(list, "No members are sharing a location yet.");

        if (!hasFittedMapForSelectedEvent && (locations.length || eventRadiusCircle)) {
            if (eventRadiusCircle && typeof map?.fitBounds === "function") {
                const bounds = eventRadiusCircle.getBounds();
                locations.forEach(location => bounds.extend([location.latitude, location.longitude]));
                map.fitBounds(bounds, { padding: [32, 32], maxZoom: 16 });
            } else if (locations.length === 1) {
                map?.setView([locations[0].latitude, locations[0].longitude], Math.max(map.getZoom(), 14));
            } else if (locations.length > 1) {
                map?.fitBounds(locations.map(location => [location.latitude, location.longitude]), { padding: [28, 28], maxZoom: 15 });
            }
            hasFittedMapForSelectedEvent = true;
        }
    } catch (error) {
        setBackendStatus(error.message);
    }
}

// Removes the prior event venue marker and walking-radius overlay.
function clearEventVenueLayers() {
    if (eventVenueMarker) map?.removeLayer(eventVenueMarker);
    if (eventRadiusCircle) map?.removeLayer(eventRadiusCircle);
    eventVenueMarker = null;
    eventRadiusCircle = null;
}

// Draws the selected event venue and its walking-distance radius on the map.
function drawEventVenueBoundary(event) {
    clearEventVenueLayers();
    const label = document.getElementById("eventBoundaryLabel");
    const latitude = Number(event?.venueLatitude);
    const longitude = Number(event?.venueLongitude);
    const radiusMeters = Number(event?.radiusMeters);
    if (
        event?.venueLatitude === null || event?.venueLatitude === undefined
        || event?.venueLongitude === null || event?.venueLongitude === undefined
        || !Number.isFinite(latitude) || !Number.isFinite(longitude)
        || !Number.isFinite(radiusMeters) || radiusMeters <= 0
    ) {
        if (label) label.textContent = "This event has no venue set, so its walking boundary cannot be shown.";
        return;
    }

    initializeMap();
    if (!map || typeof L === "undefined" || typeof L.circle !== "function") {
        if (label) label.textContent = "The map cannot display this event's venue boundary right now.";
        return;
    }
    eventRadiusCircle = L.circle([latitude, longitude], {
        radius: radiusMeters,
        color: "#f59e0b",
        weight: 3,
        fillColor: "#fbbf24",
        fillOpacity: 0.16,
        interactive: false
    }).addTo(map);
    const venuePopup = document.createElement("span");
    venuePopup.textContent = `${event.eventName} venue`;
    eventVenueMarker = L.marker([latitude, longitude]).addTo(map)
        .bindPopup(venuePopup);
    if (label) {
        const feet = Math.round(radiusMeters * 3.28084);
        label.textContent = `Venue boundary: ${radiusMeters} m (${feet.toLocaleString()} ft) from the venue. The circle is a straight-line radius, not a walking-route distance.`;
    }
    if (typeof map.fitBounds === "function" && typeof eventRadiusCircle.getBounds === "function") {
        map.fitBounds(eventRadiusCircle.getBounds(), { padding: [32, 32], maxZoom: 16 });
    }
}

// Removes member markers before rendering a refreshed location set.
function clearEventMemberMarkers() {
    for (const memberMarker of eventMemberMarkers.values()) map?.removeLayer(memberMarker);
    eventMemberMarkers.clear();
}

// Assigns a consistent marker color to each event member.
function memberColorFor(userId) {
    const key = String(userId);
    if (!eventMemberColors.has(key)) {
        const colorIndex = eventMemberColors.size % memberMarkerPalette.length;
        eventMemberColors.set(key, memberMarkerPalette[colorIndex]);
    }
    return eventMemberColors.get(key);
}

// Moves the map view to the selected member's last shared position.
function focusEventMember(location) {
    if (!map) return;
    const point = [location.latitude, location.longitude];
    const zoom = Math.max(map.getZoom(), 15);
    if (typeof map.flyTo === "function") map.flyTo(point, zoom, { duration: 0.5 });
    else map.setView(point, zoom);
    const memberMarker = eventMemberMarkers.get(String(location.userId))
        || (location.userId === currentUserId ? ownMarker : null);
    memberMarker?.openPopup?.();
}

// Creates or updates the selected member's map marker.
function upsertEventMemberMarker(location) {
    initializeMap();
    if (!map || typeof L === "undefined") return;
    const userId = String(location.userId);
    const color = memberColorFor(userId);
    let memberMarker = eventMemberMarkers.get(userId);
    if (!memberMarker) {
        const icon = L.divIcon({
            className: "map-member-marker-icon",
            html: `<span class="map-member-pin" style="--member-marker-color:${color}"></span>`,
            iconSize: [26, 26],
            iconAnchor: [13, 13]
        });
        memberMarker = L.marker([location.latitude, location.longitude], { icon }).addTo(map);
        eventMemberMarkers.set(userId, memberMarker);
    } else {
        memberMarker.setLatLng([location.latitude, location.longitude]);
    }
    memberMarker.setOpacity(location.connectionStatus === "active" ? 1 : 0.55);
    const popup = document.createElement("span");
    const label = location.userId === currentUserId ? "You" : location.username;
    popup.textContent = `${label} · ${location.connectionStatus === "active" ? "Sharing live" : `Last updated ${locationAgeText(location.recordedAt)} ago`}`;
    memberMarker.bindPopup(popup);
}

// Formats the age of a location reading for the interface.
function locationAgeText(recordedAt) {
    if (!recordedAt) return "an unknown time";
    const normalized = String(recordedAt).replace(" ", "T");
    const timestamp = Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(normalized) ? normalized : `${normalized}Z`);
    if (!Number.isFinite(timestamp)) return "an unknown time";
    const seconds = Math.max(0, Math.floor((Date.now() - timestamp) / 1000));
    if (seconds < 60) return `${seconds} seconds`;
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes} minute${minutes === 1 ? "" : "s"}`;
    const hours = Math.floor(minutes / 60);
    return `${hours} hour${hours === 1 ? "" : "s"}`;
}

// Loads pending event invitations for the signed-in user.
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
                        setInboxStatus(decision === "accept" ? "Invitation accepted." : "Invitation declined.");
                        if (decision === "accept") await refreshEvents(invite.eventId);
                    } catch (error) { setBackendStatus(error.message); }
                });
                item.appendChild(button);
            }
        }
        if (!(result.invitations || []).length) appendTextItem(list, "No pending invitations.");
    } catch (error) { setBackendStatus(error.message); }
}

// Loads friend relationships and pending requests.
async function loadFriends() {
    try {
        const result = await apiRequest("/api/friends");
        const list = document.getElementById("friendsList");
        const inboxList = document.getElementById("inboxFriendRequests");
        const friends = result.friends || [];
        if (list) list.replaceChildren();
        if (inboxList) inboxList.replaceChildren();
        for (const friend of friends) {
            const description = friend.status === "accepted"
                ? `${friend.username} · Friend`
                : `${friend.username} · request ${friend.direction}`;
            const item = list ? appendTextItem(list, description + " ") : null;
            if (friend.status === "pending" && friend.direction === "incoming") {
                if (item) {
                    for (const decision of ["accept", "decline"]) {
                        addFriendDecisionButton(item, friend, decision, false);
                    }
                }
                if (inboxList) {
                    const inboxItem = appendTextItem(inboxList, `${friend.username} sent you a friend request. `);
                    for (const decision of ["accept", "decline"]) {
                        addFriendDecisionButton(inboxItem, friend, decision, true);
                    }
                }
            } else if (item) {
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
        if (list && !friends.length) appendTextItem(list, "No friends or requests yet.");
        if (inboxList && !friends.some(friend => friend.status === "pending" && friend.direction === "incoming")) {
            appendTextItem(inboxList, "No pending friend requests.");
        }
    } catch (error) {
        setFriendsStatus(error.message);
        setInboxStatus(error.message);
    }
}

// Adds accept or decline controls for an incoming friend request.
function addFriendDecisionButton(item, friend, decision, inInbox) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = decision === "accept" ? "Accept" : "Decline";
    button.addEventListener("click", async () => {
        item.querySelectorAll("button").forEach(action => { action.disabled = true; });
        const message = decision === "accept" ? "Accepting friend request..." : "Declining friend request...";
        if (inInbox) setInboxStatus(message);
        else setFriendsStatus(message);
        try {
            await apiRequest(`/api/friends/${friend.friendshipId}/respond`, { method: "POST", body: { decision } });
            await loadFriends();
            const result = decision === "accept" ? "Friend request accepted." : "Request declined.";
            if (inInbox) setInboxStatus(result);
            else setFriendsStatus(result);
        } catch (error) {
            button.disabled = false;
            if (inInbox) setInboxStatus(error.message);
            else setFriendsStatus(error.message);
        }
    });
    item.appendChild(button);
}

// Displays status text inside the home inbox.
function setInboxStatus(message) {
    const status = document.getElementById("inboxStatus");
    if (status) status.textContent = message;
}

// Displays status text in the friends view.
function setFriendsStatus(message) {
    const status = document.getElementById("friendsStatus");
    if (status) status.textContent = message;
}

// Fetches and displays messages for an event the user has selected.
async function loadMessages(eventId) {
    try {
        const result = await apiRequest(`/api/events/${eventId}/messages`);
        const list = document.getElementById("eventMessages");
        if (!list || selectedEventId !== eventId) return;
        list.replaceChildren();
        for (const message of result.messages || []) appendTextItem(list, `${message.sender}: ${message.text}`);
    } catch (error) { setBackendStatus(error.message); }
}

// Fetches event polls and renders their options and vote controls.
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

// Fetches notifications and updates their read state in the inbox.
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
                    } catch (error) { setInboxStatus(error.message); }
                });
                item.appendChild(button);
            }
        }
        if (!(result.notifications || []).length) appendTextItem(list, "No notifications.");
    } catch (error) { setInboxStatus(error.message); }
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
// Submits account credentials and handles the authenticated session response.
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
// Navigates to the account creation page.
function goToCreateAccount() {
    window.location.href = "CreateAccount.html";
}
async function createAccount() {
    const userName = document.getElementById("userName").value;
    const firstName = document.getElementById("firstName").value;
    const lastName = document.getElementById("lastName").value;
    const email = document.getElementById("email").value;
    const birthDate = document.getElementById("birthDate").value;
    const password = document.getElementById("password").value;
    const confirmPassword = document.getElementById("confirmPassword").value;
    const message = document.getElementById("registrationMessage");
    const errors = window.CyberTrakValidation.validateRegistration({
        firstName,
        lastName,
        birthDate,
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
                birthDate,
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
function SOS() {
    const popup = document.getElementById("sosPopup");
    popup.style.display = "flex";

    const status = document.getElementById("countdown");
    const sosMessage = document.getElementById("sosMessage");
    if (status) status.textContent = "Sending alert…";
    if (sosMessage) sosMessage.textContent = "";
    return sendEventSOS();
}
async function sendEventSOS() {
    const message = document.getElementById("sosMessage");
    const status = document.getElementById("countdown");
    if (!selectedEventId) {
        if (message) message.textContent = "Select an active event before sending an alert.";
        if (status) status.textContent = "No active event";
        return;
    }
    try {
        const result = await apiRequest(`/api/events/${selectedEventId}/sos`, { method: "POST", body: {} });
        if (message) message.textContent = `Alert sent to ${result.recipientCount} event member(s).`;
        if (status) status.textContent = "Alert sent";
    } catch (error) {
        if (message) message.textContent = error.message;
        if (status) status.textContent = "Alert failed";
    }
}
// Close the result popup; an alert already sent cannot be recalled.
function cancelSOS() {
    document.getElementById("sosPopup").style.display = "none";
}
//call 911
function call911() {
    window.location.href = "tel:911";
}
// Request a one-time password reset link without revealing whether an account exists.
// Requests a password-reset email without revealing whether an account exists.
// Requests a password-reset email without revealing whether the account exists.
async function sendResetEmail() {
    const email = document.getElementById("resetEmail").value.trim();
    const message = document.getElementById("resetMessage");
    const button = document.querySelector("#forgotPasswordForm button[type='submit']");

    if (email === "") {
        message.textContent = "Please enter your email.";
        return;
    }

    if (button) button.disabled = true;
    message.textContent = "Requesting a reset link...";
    try {
        const response = await fetch("/api/auth/password-reset", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "same-origin",
            body: JSON.stringify({ email })
        });
        const result = await response.json().catch(() => ({}));
        message.textContent = response.ok
            ? result.message || "If an account exists for that email, a reset link will be sent."
            : result.error || "Could not request a reset link. Please try again later.";
    } catch {
        message.textContent = "Could not reach CyberTrak. Check your connection and try again.";
    } finally {
        if (button) button.disabled = false;
    }
}

async function completePasswordReset() {
    const message = document.getElementById("resetPasswordMessage");
    const form = document.getElementById("resetPasswordForm");
    const button = form?.querySelector("button[type='submit']");
    const token = new URLSearchParams(window.location.search || "").get("token");
    const password = document.getElementById("newPassword").value;
    const confirmation = document.getElementById("confirmNewPassword").value;

    if (!token) {
        message.textContent = "This password reset link is invalid or expired. Request a new link.";
        return;
    }
    if (password !== confirmation) {
        message.textContent = "The passwords do not match.";
        return;
    }

    if (button) button.disabled = true;
    message.textContent = "Updating your password...";
    try {
        const response = await fetch("/api/auth/password-reset/confirm", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "same-origin",
            body: JSON.stringify({ token, password })
        });
        const result = await response.json().catch(() => ({}));
        if (!response.ok) {
            const errors = Array.isArray(result.errors) ? result.errors : [result.error || "Could not update the password."];
            message.textContent = errors.join(" ");
            return;
        }
        message.textContent = result.message || "Password updated. You can now sign in.";
        form.hidden = true;
    } catch {
        message.textContent = "Could not reach CyberTrak. Check your connection and try again.";
    } finally {
        if (button) button.disabled = false;
    }
}
/*=================================================================
Search: openSearch & closeSearch                           
===================================================================*/
function openSearch() {
    const container = document.getElementById("searchContainer");
    const searchInput = document.getElementById("searchInput");

    container.classList.add("active");
    searchInput.focus();
}
function closeSearch() {
    const container = document.getElementById("searchContainer");
    const searchInput = document.getElementById("searchInput");

    container.classList.remove("active");
    searchInput.value = "";
}
/*=================================================================
Event creation: createEvent, saveEventDetails, displayEventTime
//deleteEvent, leaveEvent, inviteFriend
===================================================================*/
function goToCreateEvent() {
    window.location.href = "CreateEvent.html";
}
function saveEventDetails() {
    const eventDraft = {
        eventName: document.getElementById("eventName").value.trim(),
        date: document.getElementById("eventDate").value,
        startTime: document.getElementById("startTime").value,
        endTime: document.getElementById("endTime").value,
        location: document.getElementById("eventLocation").value.trim(),
        selectedFriends: []
    };

    //save event info
    sessionStorage.setItem("eventDraft", JSON.stringify(eventDraft));

    //go to select friends page
    window.location.href = "SelectFriends.html";
}
function displayEventTime() {
    const startTime = document.getElementById("startTime").value;
    const endTime = document.getElementById("endTime").value;

    if (startTime && endTime) {
        document.getElementById("eventTimeDisplay").textContent =
            `${startTime} - ${endTime}`;
    }
}

/*=================================================================
Friend selection: selectFriends, displayFriends, updateSelectedCount,
continueToConfirmation
===================================================================*/
function selectFriends() {
    window.location.href = "SelectFriends.html";
}
function displayFriends() {

}

function updateSelectedCount() {
    document.getElementById("selectedCount").textContent =
        selectedFriends.length + " friends selected";

    document.getElementById("continueButton").disabled =
        selectedFriends.length === 0;
}
function continueToConfirmation() {
    if (selectedFriends.length === 0) {
        alert("Please select at least one friend.");
        return;
    }
    //retrieve existing event details
    let eventDraft = JSON.parse(sessionStorage.getItem("eventDraft") || "{}");

    //save selected friends to event 
    eventDraft.selectedFriends = selectedFriends;
    sessionStorage.setItem("eventDraft", JSON.stringify(eventDraft));

    //go to confirmation page
    window.location.href = "ConfirmInvites.html"
}
//only run friend selection if the user is on the select friends page
if (document.getElementById("friendsList")) {
    displayFriends();
}

/*=================================================================
Event confirmation: displaySelectedFriends, displayEventDetails,
sendInvitations, goBackToFriends, ConfirmInvites & confirmation 
page
===================================================================*/
function displaySelectedFriends() {
    const friendsList = document.getElementById("confirmFriendsList");

    friendsList.innerHTML = "";

    if (selectedFriends.length === 0) {
        friendsList.innerHTML = "<p>No friends selected.</p>";
    }
    selectedFriends.forEach(friend => {
        const friendRow = document.createElement("div");

        friendRow.className = "confirm-friend-item";

        friendRow.innerHTML = `
            <div class="confirm-friend-avatar"> ${friend.name.charAt(0)}</div>
            <span class="confirm-friend-name">${friend.name}</span>
            <span class="confirm-check">✓</span>`;

        friendsList.appendChild(friendRow);
    });
}
function displayEventDetails() {
    const eventDetails = document.getElementById("eventDetails");

    //retrieve saved event
    const eventDraft = JSON.parse(sessionStorage.getItem("eventDraft") || "{}");

    //format the date
    const eventDate = new Date(eventDraft.date + "T00:00:00");
    const formattedDate = eventDate.toLocaleDateString("en-US", {
        weekday: "long",
        month: "long",
        day: "numeric",
        year: "numeric"
    });
    //format the time
    function formatTime(time) {
        const [hour, minute] = time.split(":");
        const date = new Date();
        date.setHours(hour, minute);

        return date.toLocaleTimeString("en-US", {
            hour: "numeric",
            minute: "2-digit"
        });
    }
    //display info
    eventDetails.innerHTML = `
        <h3>${eventDraft.eventName}</h3>
        <p><strong>Date:</strong>${formattedDate}</p>
        <p><strong>Time:</strong>${formatTime(eventDraft.startTime)}- ${formatTime(eventDraft.endTime)}</p>
        <p><strong>Location:</strong>${eventDraft.location}</p>
    `;
}
function sendInvitations() {
    const currentEvent = JSON.parse(sessionStorage.getItem("eventDraft") || "{}");
    if (selectedFriends.length === 0) {
        alert("No friends selected.");
        return;
    }
    //save invitation info
    eventDraft.invitationStatus = "sent";
    eventDraft.invitedFriends = selectedFriends;

    sessionStorage.setItem("eventDraft", JSON.stringify(currentEvent));
    //display succes message
    document.querySelector(".confirm-content").innerHTML = `
        <div class="confirm-success">
            <h1> Invitations Sent!</h1>
            <P>You have invited ${selectedFriends.length} 
            friend(s) to your event.<p>
            <button class="send-invites-button" onclick ="window.location.href='HomePage.html'">
                Return Home
            </button> 
        </div>`;
}
//go back & edit friend selection
function goBackToFriends() {
    window.location.href = "SelectFriends.html";
}

//only run friend confirmation on the ConfirmInvites page
if (document.getElementById("confirmFriendsList")) {
    displaySelectedFriends();
}
//only display event details on the confirmation page
if (document.getElementById("eventDetails")) {
    displayEventDetails();
}

/*=================================================================
Friends & menu: addFriends, joinEvent, toggleMenu    
===================================================================*/
//the menu button toggles the menu options to show or hide
function toggleMenu() {
    const menuOptions = document.getElementById("menuOptions");
    menuOptions.style.display = menuOptions.style.display === "block" ? "none" : "block";
}

/*=================================================================
SOS: SOS, cancelSOS, call911
===================================================================*/
/* sos button */
function SOS() {
    const popup = document.getElementById("sosPopup");
    popup.style.display = "flex";

    const status = document.getElementById("countdown");
    const sosMessage = document.getElementById("sosMessage");
    if (status) status.textContent = "Sending alert…";
    if (sosMessage) sosMessage.textContent = "";
    return sendEventSOS();
}
async function sendEventSOS() {
    const message = document.getElementById("sosMessage");
    const status = document.getElementById("countdown");
    if (!selectedEventId) {
        if (message) message.textContent = "Select an active event before sending an alert.";
        if (status) status.textContent = "No active event";
        return;
    }
    try {
        const result = await apiRequest(`/api/events/${selectedEventId}/sos`, { method: "POST", body: {} });
        if (message) message.textContent = `Alert sent to ${result.recipientCount} event member(s).`;
        if (status) status.textContent = "Alert sent";
    } catch (error) {
        if (message) message.textContent = error.message;
        if (status) status.textContent = "Alert failed";
    }
}
// Close the result popup; an alert already sent cannot be recalled.
function cancelSOS() {
    document.getElementById("sosPopup").style.display = "none";
}
//call 911
function call911() {
    window.location.href = "tel:911";
}
/*=================================================================
Profile: initializeProfilePreferences, saveProfile
===================================================================*/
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
/*=================================================================
Appearance: applyAppearance, updateAutoTheme
===================================================================*/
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
/*appearance ends here */


// Ends the current authenticated or demo session.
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
    } catch {
        window.alert("Could not reach CyberTrak. Check your connection and try again.");
    }
}

/*=================================================================
Location: intializeMap, setVenueCoordinatesFromMap, getLocation,
showPosition, locationError, locationErrorText
===================================================================*/
// Initialize Leaflet without requesting GPS. A location permission prompt only
// appears after a member chooses to share their location.
let map;
// Creates the Leaflet map and its base layers.
function initializeMap() {
    const mapElement = document.getElementById("map");
    if (!mapElement || map || typeof L === "undefined") return;
    map = L.map(mapElement).setView([39.5, -98.35], 4);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap contributors"
    }).addTo(map);
    if (typeof map.on === "function") map.on("click", setVenueCoordinatesFromMap);
}

// Uses a map click to fill the event venue coordinates.
function setVenueCoordinatesFromMap(event) {
    if (!venuePickerActive || !event?.latlng) return;
    document.getElementById("eventVenueLatitude").value = event.latlng.lat.toFixed(6);
    document.getElementById("eventVenueLongitude").value = event.latlng.lng.toFixed(6);
    const status = document.getElementById("venuePickerStatus");
    if (status) status.textContent = "Venue coordinates selected. Add a venue name before creating the event.";
    venuePickerActive = false;
}
//Get user location
// Requests browser permission and retrieves the user's current location.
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

    initializeMap();
    if (!map) {
        const message = document.getElementById("locationMessage");
        if (message) message.textContent = "The map could not be loaded.";
        return;
    }
    if (selectedEventId && currentUserId !== null) {
        const currentUserKey = String(currentUserId);
        const sharedMarker = eventMemberMarkers.get(currentUserKey);
        if (sharedMarker) {
            sharedMarker.setLatLng([latitude, longitude]);
            eventMemberMarkers.delete(currentUserKey);
            ownMarker = sharedMarker;
        }
    }
    if (ownMarker) {
        ownMarker.setLatLng([latitude, longitude]);
    } else {
        ownMarker = L.marker([latitude, longitude])
            .addTo(map)
            .bindPopup("You are here!");
    }
    if (!selectedEventId || !hasFittedMapForSelectedEvent) map.setView([latitude, longitude], 15);
    const message = document.getElementById("locationMessage");
    if (message) message.textContent = "Your location has been found.";
}

// Handles geolocation failures and updates the location status.
function locationError(error) {
    console.log("Unable to get your location.");
    document.getElementById("locationMessage").textContent = locationErrorText(error);
}

// Converts browser geolocation error codes into readable messages.
function locationErrorText(error) {
    const messages = {
        1: "Location permission was denied.",
        2: "Your location is unavailable.",
        3: "The location request timed out."
    };
    return error && messages[error.code]
        ? messages[error.code]
        : "Unable to get your location.";
}