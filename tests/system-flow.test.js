// Runs an end-to-end style flow through the app using mocked services.
const assert = require("node:assert/strict");
const test = require("node:test");
const { createApp } = require("./app-fixture");

function createOfflineApi() {
    const state = {
        events: [],
        invitations: [{ invitationId: 1, eventId: 1, eventName: "Invited meetup", status: "pending" }],
        friends: [{ friendshipId: 1, direction: "incoming", status: "pending" }],
        messages: new Map(),
        polls: new Map(),
        locations: new Map(),
        notifications: [],
        profile: { pushNotificationsEnabled: true, appearance: "light" },
        nextEventId: 2,
        nextInvitationId: 2,
        nextMessageId: 1,
        nextPollId: 1,
        nextOptionId: 1,
        nextNotificationId: 1
    };

    const jsonResponse = (body, status = 200) => ({
        ok: status >= 200 && status < 300,
        status,
        json: async () => body
    });
    const noContent = () => ({ ok: true, status: 204, json: async () => ({}) });

    return async (input, options = {}) => {
        const url = new URL(input, "http://tracker.test");
        if (url.origin !== "http://tracker.test") {
            throw new Error(`Unexpected external network request: ${url.href}`);
        }

        const method = options.method || "GET";
        const body = options.body ? JSON.parse(options.body) : {};
        let match = url.pathname.match(/^\/api\/event-invitations\/(\d+)\/respond$/);
        if (match && method === "POST") {
            const invitation = state.invitations.find(item => item.invitationId === Number(match[1]));
            invitation.status = body.decision === "accept" ? "accepted" : "declined";
            if (invitation.status === "accepted") {
                state.events.push({ eventId: invitation.eventId, eventName: invitation.eventName });
            }
            return jsonResponse({ status: invitation.status });
        }
        if (url.pathname === "/api/event-invitations" && method === "GET") {
            return jsonResponse({ invitations: state.invitations });
        }
        if (url.pathname === "/api/events" && method === "GET") {
            return jsonResponse({ events: state.events });
        }
        if (url.pathname === "/api/events" && method === "POST") {
            const event = { eventId: state.nextEventId++, eventName: body.eventName };
            state.events.push(event);
            return jsonResponse(event);
        }
        if (url.pathname === "/api/friends" && method === "GET") {
            return jsonResponse({ friends: state.friends });
        }
        match = url.pathname.match(/^\/api\/friends\/(\d+)\/respond$/);
        if (match && method === "POST") {
            const friend = state.friends.find(item => item.friendshipId === Number(match[1]));
            friend.status = body.decision === "accept" ? "accepted" : "declined";
            return jsonResponse({ status: friend.status });
        }
        match = url.pathname.match(/^\/api\/events\/(\d+)\/invitations$/);
        if (match && method === "POST") {
            const invitation = {
                invitationId: state.nextInvitationId++,
                eventId: Number(match[1]),
                eventName: `Invitation for ${body.usernameOrEmail}`,
                status: "pending"
            };
            state.invitations.push(invitation);
            return jsonResponse(invitation);
        }
        match = url.pathname.match(/^\/api\/events\/(\d+)\/messages$/);
        if (match) {
            const messages = state.messages.get(Number(match[1])) || [];
            if (method === "POST") {
                messages.push({ messageId: state.nextMessageId++, text: body.text });
                state.messages.set(Number(match[1]), messages);
                return jsonResponse({ status: "sent" });
            }
            return jsonResponse({ messages });
        }
        match = url.pathname.match(/^\/api\/events\/(\d+)\/polls(?:\/(\d+)\/vote)?$/);
        if (match) {
            const eventId = Number(match[1]);
            if (match[2] && method === "POST") {
                const poll = (state.polls.get(eventId) || []).find(item => item.pollId === Number(match[2]));
                const option = poll.options.find(item => item.optionId === body.optionId);
                option.votes += 1;
                return jsonResponse({ status: "voted" });
            }
            if (method === "POST") {
                const poll = {
                    pollId: state.nextPollId++,
                    question: body.question,
                    options: body.options.map(text => ({
                        optionId: state.nextOptionId++,
                        text,
                        votes: 0
                    }))
                };
                state.polls.set(eventId, [...(state.polls.get(eventId) || []), poll]);
                return jsonResponse({ pollId: poll.pollId });
            }
            return jsonResponse({ polls: state.polls.get(eventId) || [] });
        }
        match = url.pathname.match(/^\/api\/events\/(\d+)\/location-sharing$/);
        if (match && method === "PUT") {
            return jsonResponse({ enabled: body.enabled });
        }
        match = url.pathname.match(/^\/api\/events\/(\d+)\/location$/);
        if (match && method === "PUT") {
            state.locations.set(Number(match[1]), [{ ...body, latitude: body.latitude, longitude: body.longitude }]);
            return jsonResponse({ status: "updated" });
        }
        match = url.pathname.match(/^\/api\/events\/(\d+)\/locations$/);
        if (match && method === "GET") {
            return jsonResponse({ locations: state.locations.get(Number(match[1])) || [] });
        }
        match = url.pathname.match(/^\/api\/events\/(\d+)\/sos$/);
        if (match && method === "POST") {
            state.notifications.push({
                notificationId: state.nextNotificationId++,
                eventId: Number(match[1]),
                type: "sos",
                isRead: false
            });
            return jsonResponse({ status: "sent" });
        }
        match = url.pathname.match(/^\/api\/notifications\/(\d+)\/read$/);
        if (match && method === "PUT") {
            const notification = state.notifications.find(item => item.notificationId === Number(match[1]));
            notification.isRead = true;
            return noContent();
        }
        if (url.pathname === "/api/notifications" && method === "GET") {
            return jsonResponse({ notifications: state.notifications });
        }
        if (url.pathname === "/api/profile" && method === "GET") {
            return jsonResponse({ profile: state.profile });
        }
        if (url.pathname === "/api/profile" && method === "PUT") {
            Object.assign(state.profile, body);
            return jsonResponse({ profile: state.profile });
        }
        match = url.pathname.match(/^\/api\/events\/(\d+)$/);
        if (match && method === "DELETE") {
            state.events = state.events.filter(event => event.eventId !== Number(match[1]));
            return noContent();
        }
        if (url.pathname === "/api/auth/me" && method === "GET") {
            return jsonResponse({ csrfToken: "offline-csrf-token" });
        }
        if (url.pathname === "/api/auth/logout" && method === "POST") {
            return noContent();
        }
        return jsonResponse({ error: `Unhandled offline API request: ${method} ${url.pathname}` }, 404);
    };
}

test("offline system journey covers events, friends, invitations, location, chat, polls, and alerts", async () => {
    const { app } = createApp({ fetch: createOfflineApi() });
    app.window.location.replace = destination => { app.window.location.href = destination; };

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
    await app.logout();
    assert.equal(app.window.location.href, "LoginPage.html");
});
