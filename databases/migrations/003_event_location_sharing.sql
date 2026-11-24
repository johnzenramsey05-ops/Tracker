-- Add per-event location sharing consent for existing CyberTrak databases.
-- Existing members remain opted out until they explicitly enable sharing.
ALTER TABLE eventmembers
    ADD COLUMN location_sharing_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN location_sharing_started_at DATETIME NULL;
