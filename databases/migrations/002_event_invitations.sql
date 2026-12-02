-- Add invitations to an existing CyberTrak database.
CREATE TABLE IF NOT EXISTS event_invitations (
    invitation_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    event_id INT NOT NULL,
    invited_user_id INT NOT NULL,
    invited_by INT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'accepted', 'declined', 'revoked')),
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    responded_at DATETIME,
    UNIQUE KEY event_invitations_event_user_uq (event_id, invited_user_id),
    KEY event_invitations_user_status_idx (invited_user_id, status, created_at),
    CONSTRAINT event_invitations_event_fk FOREIGN KEY (event_id)
        REFERENCES events(event_id) ON DELETE CASCADE,
    CONSTRAINT event_invitations_user_fk FOREIGN KEY (invited_user_id)
        REFERENCES users(user_id) ON DELETE CASCADE,
    CONSTRAINT event_invitations_inviter_fk FOREIGN KEY (invited_by)
        REFERENCES users(user_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
