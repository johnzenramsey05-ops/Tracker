-- Ensure tables needed by profiles/preferences, messages, polls, and SOS exist.
-- CREATE TABLE IF NOT EXISTS makes this migration safe to rerun.
CREATE TABLE IF NOT EXISTS user_preferences (
    user_id INT NOT NULL PRIMARY KEY,
    push_notifications_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    appearance VARCHAR(20) NOT NULL DEFAULT 'system'
        CHECK (appearance IN ('system', 'automatic', 'light', 'dark')),
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT user_preferences_user_fk FOREIGN KEY (user_id)
        REFERENCES users(user_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS messages (
    message_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    event_id INT NOT NULL,
    sender_id INT NOT NULL,
    message_text VARCHAR(2000) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY messages_event_time_idx (event_id, created_at),
    CONSTRAINT messages_event_fk FOREIGN KEY (event_id)
        REFERENCES events(event_id) ON DELETE CASCADE,
    CONSTRAINT messages_sender_fk FOREIGN KEY (sender_id)
        REFERENCES users(user_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS polls (
    poll_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    event_id INT NOT NULL,
    created_by INT NOT NULL,
    question VARCHAR(500) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    closes_at DATETIME,
    KEY polls_event_idx (event_id, created_at),
    CONSTRAINT polls_event_fk FOREIGN KEY (event_id)
        REFERENCES events(event_id) ON DELETE CASCADE,
    CONSTRAINT polls_creator_fk FOREIGN KEY (created_by)
        REFERENCES users(user_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS poll_options (
    option_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    poll_id INT NOT NULL,
    option_text VARCHAR(255) NOT NULL,
    UNIQUE KEY poll_options_text_uq (poll_id, option_text),
    UNIQUE KEY poll_options_poll_option_uq (poll_id, option_id),
    CONSTRAINT poll_options_poll_fk FOREIGN KEY (poll_id)
        REFERENCES polls(poll_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS poll_votes (
    poll_id INT NOT NULL,
    option_id INT NOT NULL,
    user_id INT NOT NULL,
    voted_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (poll_id, user_id),
    CONSTRAINT poll_votes_option_fk FOREIGN KEY (poll_id, option_id)
        REFERENCES poll_options(poll_id, option_id) ON DELETE CASCADE,
    CONSTRAINT poll_votes_user_fk FOREIGN KEY (user_id)
        REFERENCES users(user_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS sos_alerts (
    sos_alert_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    event_id INT NOT NULL,
    sender_id INT NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY sos_alerts_sender_cooldown_idx (event_id, sender_id, created_at),
    CONSTRAINT sos_alerts_event_fk FOREIGN KEY (event_id)
        REFERENCES events(event_id) ON DELETE CASCADE,
    CONSTRAINT sos_alerts_sender_fk FOREIGN KEY (sender_id)
        REFERENCES users(user_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
