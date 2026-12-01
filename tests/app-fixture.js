const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const appScript = fs.readFileSync(
    path.join(__dirname, "..", "JavaScript.js"),
    "utf8"
);

function createApp(options = {}) {
    const elements = new Map();
    const makeElement = () => ({
        style: {},
        value: "",
        textContent: "",
        handlers: {},
        addEventListener(name, callback) {
            this.handlers[name] = callback;
        },
        querySelector() {
            return { disabled: false };
        },
        reset() {
            this.wasReset = true;
        },
        focus() {
            this.focused = true;
        }
    });

    for (const id of [
        "locationMessage",
        "userName",
        "firstName",
        "lastName",
        "email",
        "confirmPassword",
        "registrationMessage",
        "usernameOrEmail",
        "loginMessage",
        "password",
        "resetEmail",
        "resetMessage",
        "searchButton",
        "search-container",
        "searchInput",
        "createEventForm",
        "eventName",
        "eventDescription",
        "eventDate",
        "eventTime",
        "eventDurationHours",
        "eventRadius",
        "eventVenueName",
        "eventVenueAddress",
        "eventVenueLatitude",
        "eventVenueLongitude",
        "venuePickerStatus"
    ]) {
        elements.set(id, makeElement());
    }

    const rootAttributes = {};
    const listeners = {};
    const document = {
        documentElement: {
            setAttribute(name, value) {
                rootAttributes[name] = value;
            }
        },
        hidden: false,
        getElementById(id) {
            if (!elements.has(id)) {
                elements.set(id, makeElement());
            }
            return elements.get(id);
        },
        querySelectorAll() {
            return [];
        },
        querySelector() {
            return makeElement();
        },
        addEventListener(name, callback) {
            listeners[name] = callback;
        }
    };

    const matchMedia = {
        matches: options.prefersDark ?? false,
        addEventListener() {}
    };
    const storage = new Map(
        Object.entries(options.storage || {})
    );
    const intervals = [];
    const localStorage = {
        getItem(key) {
            return storage.has(key) ? storage.get(key) : null;
        },
        setItem(key, value) {
            storage.set(key, String(value));
        },
        removeItem(key) {
            storage.delete(key);
        }
    };

    const sandbox = {
        console: { log() {} },
        document,
        localStorage,
        navigator: options.navigator || {},
        window: {
            location: { href: "" },
            CyberTrakValidation: require("../validation.js"),
            matchMedia() {
                return matchMedia;
            },
            setTimeout(callback) {
                callback();
            },
            setInterval(callback, delay) {
                const id = intervals.length + 1;
                intervals.push({ id, callback, delay });
                return id;
            },
            clearInterval() {},
            clearTimeout() {}
        },
        alert() {},
        fetch: options.fetch || (async () => ({ ok: false, json: async () => ({}) })),
        L: options.leaflet,
        Date
    };
    vm.createContext(sandbox);
    vm.runInContext(appScript, sandbox, { filename: "JavaScript.js" });

    return {
        app: sandbox,
        run(code) {
            return vm.runInContext(`(async () => { ${code} })()`, sandbox);
        },
        elements,
        listeners,
        rootAttributes,
        storage,
        intervals
    };
}

function createLeafletMock() {
    const calls = {
        map: [],
        setView: [],
        tileLayer: [],
        marker: [],
        setLatLng: [],
        events: {}
    };
    const map = {
        setView(coords, zoom) {
            calls.setView.push({ coords, zoom });
            return this;
        },
        on(name, callback) {
            calls.events[name] = callback;
            return this;
        }
    };
    const marker = {
        addTo(targetMap) {
            assert.equal(targetMap, map);
            return this;
        },
        bindPopup() {
            return this;
        },
        openPopup() {
            return this;
        },
        setLatLng(coords) {
            calls.setLatLng.push(coords);
        }
    };
    const leaflet = {
        map(containerId) {
            calls.map.push(containerId);
            return map;
        },
        tileLayer(url, options) {
            calls.tileLayer.push({ url, options });
            return { addTo() {} };
        },
        marker(coords) {
            calls.marker.push(coords);
            return marker;
        }
    };
    return { calls, leaflet };
}

module.exports = { createApp, createLeafletMock };
