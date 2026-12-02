-- Add login session storage to an existing CyberTrak database.
-- Existing session cookies are not migrated; users can log in after applying.
CREATE TABLE IF NOT EXISTS user_sessions (
    session_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    session_token_hash CHAR(64) NOT NULL,
    csrf_token_hash CHAR(64) NOT NULL,
    expires_at DATETIME NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY user_sessions_token_uq (session_token_hash),
    KEY user_sessions_user_expiry_idx (user_id, expires_at),
    KEY user_sessions_expiry_idx (expires_at),
    CONSTRAINT user_sessions_user_fk FOREIGN KEY (user_id)
        REFERENCES users(user_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
