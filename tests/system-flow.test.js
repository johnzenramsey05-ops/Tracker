// Runs an end-to-end style flow through the app using mocked services.
const assert = require("node:assert/strict");
const test = require("node:test");
const { createApp } = require("./app-fixture");

test("offline system journey covers events, friends, invitations, location, chat, polls, and alerts", async () => {
    let unexpectedNetworkCalls = 0;
    const { app, storage } = createApp({
        fetch: async () => {
            unexpectedNetworkCalls += 1;
            throw new Error("The offline system journey should not call the server.");
        }
    });
    app.window.location.replace = destination => { app.window.location.href = destination; };
    app.enterDemoMode();

    // Accept an invitation and verify the resulting event appears in the event list.
    const invites = await app.apiRequest("/api/event-invitations");
    assert.ok(invites.invitations.length > 0);
    const invite = invites.invitations[0];
    await app.apiRequest(`/api/event-invitations/${invite.invitationId}/respond`, {
        method: "POST",
        body: { decision: "accept" }
    });
    assert.ok((await app.apiRequest("/api/events")).events.some(event => event.eventId === invite.eventId));

    // Create an event with the venue and boundary settings used by the frontend.
    const created = await app.apiRequest("/api/events", {
        method: "POST",
        body: {
            eventName: "System journey meetup",
            eventDate: "2026-12-03",
            eventTime: "18:00",
            radiusMeters: 250,
            location: { name: "Campus Center", latitude: 34.3668, longitude: -89.5192 }
        }
    });
    const eventId = created.eventId;
    assert.ok((await app.apiRequest("/api/events")).events.some(event => event.eventId === eventId));

    // Exercise friend request/accept, event invitation, and event messaging.
    const friends = await app.apiRequest("/api/friends");
    const incoming = friends.friends.find(friend => friend.direction === "incoming" && friend.status === "pending");
    assert.ok(incoming, "demo data should contain a pending friend request");
    await app.apiRequest(`/api/friends/${incoming.friendshipId}/respond`, {
        method: "POST",
        body: { decision: "accept" }
    });
    assert.equal(
        (await app.apiRequest("/api/friends")).friends.find(friend => friend.friendshipId === incoming.friendshipId).status,
        "accepted"
    );
    await app.apiRequest(`/api/events/${eventId}/invitations`, {
        method: "POST",
        body: { usernameOrEmail: "samdemo" }
    });
    const sentInvite = (await app.apiRequest("/api/event-invitations")).invitations
        .find(item => item.eventName === "Invitation for samdemo");
    assert.ok(sentInvite, "sending an invitation should add it to the invitation list");
    await app.apiRequest(`/api/events/${eventId}/messages`, {
        method: "POST",
        body: { text: "Meet at the north entrance." }
    });
    assert.ok((await app.apiRequest(`/api/events/${eventId}/messages`)).messages.some(message => message.text === "Meet at the north entrance."));

    // Exercise poll creation/voting and sharing a location.
    await app.apiRequest(`/api/events/${eventId}/polls`, {
        method: "POST",
        body: { question: "Which entrance?", options: ["North", "South"] }
    });
    const polls = await app.apiRequest(`/api/events/${eventId}/polls`);
    assert.equal(polls.polls[0].question, "Which entrance?");
    await app.apiRequest(`/api/events/${eventId}/polls/${polls.polls[0].pollId}/vote`, {
        method: "POST",
        body: { optionId: polls.polls[0].options[0].optionId }
    });
    assert.equal((await app.apiRequest(`/api/events/${eventId}/polls`)).polls[0].options[0].votes, 1);
    await app.apiRequest(`/api/events/${eventId}/location-sharing`, {
        method: "PUT",
        body: { enabled: true }
    });
    await app.apiRequest(`/api/events/${eventId}/location`, {
        method: "PUT",
        body: { latitude: 34.3668, longitude: -89.5192, accuracyMeters: 8 }
    });
    assert.equal((await app.apiRequest(`/api/events/${eventId}/locations`)).locations[0].latitude, 34.3668);

    // SOS must create a notification; mark it read, then remove the event.
    await app.apiRequest(`/api/events/${eventId}/sos`, { method: "POST" });
    const notifications = await app.apiRequest("/api/notifications");
    const sos = notifications.notifications.find(notification => notification.eventId === eventId && notification.type === "sos");
    assert.ok(sos, "SOS should create a notification");
    await app.apiRequest(`/api/notifications/${sos.notificationId}/read`, { method: "PUT" });
    assert.equal(
        (await app.apiRequest("/api/notifications")).notifications.find(notification => notification.notificationId === sos.notificationId).isRead,
        true
    );

    // Profile preferences persist across requests, then the demo session can log out.
    await app.apiRequest("/api/profile", {
        method: "PUT",
        body: { pushNotificationsEnabled: false, appearance: "dark" }
    });
    const profile = await app.apiRequest("/api/profile");
    assert.equal(profile.profile.pushNotificationsEnabled, false);
    assert.equal(profile.profile.appearance, "dark");
    await app.apiRequest(`/api/events/${eventId}`, { method: "DELETE" });
    assert.ok(!(await app.apiRequest("/api/events")).events.some(event => event.eventId === eventId));
    assert.equal(unexpectedNetworkCalls, 0);
    assert.equal(storage.get("cybertrak-demo-active"), "true");
    await app.logout();
    assert.equal(storage.has("cybertrak-demo-active"), false);
    assert.equal(app.window.location.href, "LoginPage.html");
});
