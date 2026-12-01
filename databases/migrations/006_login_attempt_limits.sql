-- Persist per-identity and per-IP login throttling buckets.
CREATE TABLE IF NOT EXISTS login_attempt_limits (
    bucket_key CHAR(64) NOT NULL PRIMARY KEY,
    failed_attempts SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    window_started_at DATETIME NOT NULL,
    locked_until DATETIME,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,
    KEY login_attempt_limits_updated_idx (updated_at),
    KEY login_attempt_limits_locked_idx (locked_until)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
