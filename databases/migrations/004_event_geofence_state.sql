-- Track clear inside/outside transitions to avoid duplicate boundary alerts.
-- Existing event members start inside until a GPS fix proves otherwise.
ALTER TABLE eventmembers
    ADD COLUMN geofence_outside BOOLEAN NOT NULL DEFAULT FALSE;
