-- Day 11 (FR-56, FR-57): branch office holidays, the HQ notification centre and announcement categories.

-- FR-56: a JMB office closed for a holiday. Telegram complaints, emergencies and bookings keep working; the bot tells
-- residents the office is closed and when it reopens. Cancelled holidays stay for the record.
CREATE TABLE IF NOT EXISTS property_holidays (
    id                 SERIAL PRIMARY KEY,
    property_id        INTEGER NOT NULL REFERENCES properties(id),
    title              TEXT NOT NULL,
    starts_on          DATE NOT NULL,
    ends_on            DATE NOT NULL,
    reopens_on         DATE NOT NULL,
    emergency_phone    TEXT,
    notify_residents   BOOLEAN NOT NULL DEFAULT true,
    created_by         INTEGER REFERENCES staff_users(id),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    cancelled_at       TIMESTAMPTZ,
    reopened_notice_at TIMESTAMPTZ,
    CHECK (ends_on >= starts_on AND reopens_on > ends_on)
);
CREATE INDEX IF NOT EXISTS property_holidays_dates_idx ON property_holidays (property_id, starts_on, ends_on);

-- FR-57: what happened in each branch, for HQ (and the branch's own office). Each login keeps its own "read".
CREATE TABLE IF NOT EXISTS notifications (
    id           BIGSERIAL PRIMARY KEY,
    property_id  INTEGER REFERENCES properties(id),
    category     TEXT NOT NULL CHECK (category IN ('emergency', 'escalated', 'holiday', 'reopened', 'announcement')),
    urgent       BOOLEAN NOT NULL DEFAULT false,
    title        TEXT NOT NULL,
    body         TEXT NOT NULL DEFAULT '',
    link         TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS notifications_property_idx ON notifications (property_id, created_at DESC);
CREATE TABLE IF NOT EXISTS notification_reads (
    notification_id BIGINT NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    staff_id        INTEGER NOT NULL REFERENCES staff_users(id) ON DELETE CASCADE,
    read_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (notification_id, staff_id)
);

-- FR-49 extended: a category, and an optional later sending time. Sent ones have sent_at.
ALTER TABLE announcements ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT 'general';
ALTER TABLE announcements ADD COLUMN IF NOT EXISTS send_at TIMESTAMPTZ;
ALTER TABLE announcements ADD COLUMN IF NOT EXISTS sent_at TIMESTAMPTZ;
UPDATE announcements SET sent_at = created_at WHERE sent_at IS NULL AND send_at IS NULL;
