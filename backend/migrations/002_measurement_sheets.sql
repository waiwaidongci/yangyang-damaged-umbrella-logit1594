-- Measurement sheets, workbench re-measures and claim orders.
CREATE TABLE measurement_sheets (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    sheet text NOT NULL CHECK (char_length(sheet) BETWEEN 1 AND 40),
    kind text NOT NULL CHECK (kind IN ('intake','supplement','recheck')),
    checksum char(64) NOT NULL,
    request_key text,
    submitted_by uuid REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, sheet),
    UNIQUE (run_id, submitted_by, request_key)
);
CREATE TABLE measurements (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    sheet_id uuid NOT NULL REFERENCES measurement_sheets(id) ON DELETE CASCADE,
    umbrella_id text NOT NULL CHECK (char_length(umbrella_id) BETWEEN 1 AND 48),
    reading jsonb NOT NULL CHECK (jsonb_typeof(reading) = 'object'),
    donor_probability double precision NOT NULL CHECK (donor_probability BETWEEN 0 AND 1),
    recommendation text NOT NULL CHECK (recommendation IN ('keep-for-repair','parts-donor','measure-fitting-again')),
    settled_by uuid,
    settled_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (sheet_id, umbrella_id)
);
CREATE INDEX measurements_umbrella ON measurements (run_id, umbrella_id, created_at, id);
CREATE TABLE umbrella_states (
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    umbrella_id text NOT NULL CHECK (char_length(umbrella_id) BETWEEN 1 AND 48),
    status text NOT NULL CHECK (status IN ('resolved','awaiting-remeasure','claimed')),
    resolution text CHECK (resolution IN ('keep-for-repair','parts-donor')),
    resolution_basis text CHECK (resolution_basis IN ('agreement','recheck','claim')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, umbrella_id),
    CHECK ((status = 'awaiting-remeasure') = (resolution IS NULL))
);
CREATE TABLE rechecks (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    umbrella_id text NOT NULL,
    decided_by uuid NOT NULL REFERENCES users(id),
    decision text NOT NULL CHECK (decision IN ('keep-for-repair','parts-donor')),
    note text CHECK (note IS NULL OR char_length(note) BETWEEN 1 AND 600),
    seen jsonb NOT NULL CHECK (jsonb_typeof(seen) = 'array'),
    reading_id uuid REFERENCES measurements(id),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX rechecks_umbrella ON rechecks (run_id, umbrella_id, created_at);
CREATE TABLE claim_orders (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    submitted_by uuid NOT NULL REFERENCES users(id),
    request_key text,
    checksum char(64) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, submitted_by, request_key)
);
CREATE TABLE claim_items (
    id uuid PRIMARY KEY,
    order_id uuid NOT NULL REFERENCES claim_orders(id) ON DELETE CASCADE,
    run_id uuid NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    umbrella_id text NOT NULL,
    disposition text NOT NULL CHECK (disposition IN ('keep-for-repair','parts-donor')),
    reading_snapshot jsonb NOT NULL CHECK (jsonb_typeof(reading_snapshot) = 'array'),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','traced')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, umbrella_id)
);
CREATE TABLE claim_follow_ups (
    id uuid PRIMARY KEY,
    claim_item_id uuid NOT NULL REFERENCES claim_items(id) ON DELETE CASCADE,
    measurement_id uuid NOT NULL REFERENCES measurements(id) ON DELETE CASCADE,
    reason text NOT NULL,
    details jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (claim_item_id, measurement_id)
);
