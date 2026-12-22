CREATE TABLE IF NOT EXISTS customers (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    phone      text NOT NULL UNIQUE,
    name       text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS tee_times (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    starts_at   timestamptz NOT NULL UNIQUE,
    capacity    int NOT NULL DEFAULT 4 CHECK (capacity > 0),
    -- seats sold outside this agent (pro shop, website)
    sold_elsewhere int NOT NULL DEFAULT 0 CHECK (sold_elsewhere BETWEEN 0 AND capacity),
    price_cents int NOT NULL CHECK (price_cents >= 0)   -- per player
);

CREATE TABLE IF NOT EXISTS calls (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    phone      text,
    channel    text NOT NULL,                           -- phone | text
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at   timestamptz
);

CREATE TABLE IF NOT EXISTS bookings (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code         text NOT NULL UNIQUE,
    tee_time_id  bigint NOT NULL REFERENCES tee_times,
    customer_id  bigint NOT NULL REFERENCES customers,
    call_id      bigint REFERENCES calls,
    players      int NOT NULL CHECK (players BETWEEN 1 AND 4),
    total_cents  int NOT NULL,
    status       text NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'cancelled')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    cancelled_at timestamptz
);
-- One live booking per customer per slot: a repeated "yes" can never double-book.
CREATE UNIQUE INDEX IF NOT EXISTS one_live_booking
    ON bookings (tee_time_id, customer_id) WHERE status = 'confirmed';

CREATE TABLE IF NOT EXISTS call_events (
    id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    call_id bigint NOT NULL REFERENCES calls ON DELETE CASCADE,
    at      timestamptz NOT NULL DEFAULT now(),
    kind    text NOT NULL,                              -- caller | agent | tool | latency | error
    data    jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS call_events_by_call ON call_events (call_id, id);
