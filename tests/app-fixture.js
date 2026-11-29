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
        classList: {
            add(value) {
                this.values.add(value);
            },
            remove(value) {
                this.values.delete(value);
            },
            contains(value) {
                return this.values.has(value);
            },
            values: new Set()
        },
        focus() {
            this.focused = true;
        }
    });

    for (const id of [
        "locationMessage",
        "resetEmail",
        "resetMessage",
        "searchContainer",
        "searchInput"
    ]) {
        elements.set(id, makeElement());
    }
    for (const id of options.elementIds || []) {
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
            return elements.get(id) || null;
        },
        querySelectorAll() {
            return [];
        },
        querySelector(selector) {
            return options.selectors && options.selectors[selector] || null;
        },
        createElement() {
            return {
                classList: {
                    add() {}
                }
            };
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
    const localStorage = {
        getItem(key) {
            return storage.has(key) ? storage.get(key) : null;
        },
        setItem(key, value) {
            storage.set(key, String(value));
        }
    };

    const sandbox = {
        console: { log() {} },
        document,
        localStorage,
        sessionStorage: createStorage(options.sessionStorage),
        navigator: options.navigator || {},
        window: {
            location: { href: "" },
            CyberTrakValidation: require("../validation.js"),
            matchMedia() {
                return matchMedia;
            }
        },
        alert() {},
        L: options.leaflet,
        setInterval(callback, delay) {
            timers.push({ callback, delay, active: true });
            return timers.length;
        },
        clearInterval(id) {
            if (timers[id - 1]) {
                timers[id - 1].active = false;
            }
        },
        Date
    };
    const timers = [];
    vm.createContext(sandbox);
    vm.runInContext(appScript, sandbox, { filename: "JavaScript.js" });

    return {
        app: sandbox,
        elements,
        listeners,
        rootAttributes,
        storage,
        timers,
        sessionStorage: sandbox.sessionStorage
    };
}

function createStorage(initialValues = {}) {
    const values = new Map(Object.entries(initialValues));
    return {
        getItem(key) {
            return values.has(key) ? values.get(key) : null;
        },
        setItem(key, value) {
            values.set(key, String(value));
        },
        removeItem(key) {
            values.delete(key);
        }
    };
}

function createLeafletMock() {
    const calls = {
        map: [],
        setView: [],
        tileLayer: [],
        marker: [],
        setLatLng: []
    };
    const map = {
        setView(coords, zoom) {
            calls.setView.push({ coords, zoom });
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
