-- 同一实体垫在同一台架转 180° 的成对复测：两个朝向、空载/带载各一份读数，
-- 一个复测案件只产出一份朝向无关的签借结论；借单仍唯一落在 pad_loans。

CREATE TABLE retest_batches (
    code text PRIMARY KEY,
    created_by text NOT NULL REFERENCES users(username),
    status text NOT NULL DEFAULT 'completed' CHECK (status IN ('running','completed','failed')),
    item_count integer NOT NULL DEFAULT 0 CHECK (item_count >= 0),
    elapsed_ms integer NOT NULL DEFAULT 0 CHECK (elapsed_ms >= 0),
    limit_ms integer NOT NULL DEFAULT 40000 CHECK (limit_ms > 0),
    result jsonb NOT NULL DEFAULT '{}'::jsonb,
    idempotency_key text UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE TABLE retest_cases (
    code text PRIMARY KEY,
    batch text REFERENCES retest_batches(code),
    fitting text NOT NULL REFERENCES seat_fittings(code),
    hull text NOT NULL REFERENCES rental_hulls(code),
    pad text NOT NULL REFERENCES seat_pads(code),
    wave integer NOT NULL DEFAULT 1 CHECK (wave >= 1),
    idempotency_key text UNIQUE,
    status text NOT NULL DEFAULT 'collecting'
        CHECK (status IN ('collecting','concluded','signed')),
    verdict text CHECK (verdict IN ('pass','fail')),
    detail jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_by text NOT NULL REFERENCES users(username),
    created_at timestamptz NOT NULL DEFAULT now(),
    concluded_at timestamptz,
    signed_at timestamptz
);
CREATE INDEX retest_cases_batch ON retest_cases(batch);
CREATE INDEX retest_cases_pad ON retest_cases(pad);
-- 同一实体垫同时只能有一个未签借结案的复测案件：两班并发各提一个朝向时
-- 也会收敛到同一案件，不会各开各的借单。
CREATE UNIQUE INDEX retest_cases_open_pad
    ON retest_cases(pad) WHERE status IN ('collecting','concluded');

CREATE TABLE retest_maps (
    case_code text NOT NULL REFERENCES retest_cases(code) ON DELETE CASCADE,
    orientation text NOT NULL CHECK (orientation IN ('A','B')),
    load_state text NOT NULL CHECK (load_state IN ('empty','loaded')),
    tray_ref text NOT NULL UNIQUE,
    load_kg integer NOT NULL CHECK (load_kg >= 0),
    level_delta_mm integer NOT NULL CHECK (level_delta_mm BETWEEN -30 AND 30),
    brackets_latched boolean NOT NULL,
    meter_points double precision[] NOT NULL CHECK (cardinality(meter_points) = 6),
    raw_bias double precision NOT NULL,
    submitted_by text NOT NULL REFERENCES users(username),
    submitted_at timestamptz NOT NULL DEFAULT now(),
    idempotency_key text,
    PRIMARY KEY (case_code, orientation, load_state)
);
CREATE INDEX retest_maps_case_state ON retest_maps(case_code, load_state);

-- 客户端重试幂等记录（朝向提交与签借），重放同一键返回同一份结果。
CREATE TABLE retest_idempotency (
    idempotency_key text PRIMARY KEY,
    scope text NOT NULL,
    request_digest text NOT NULL,
    status_code integer NOT NULL DEFAULT 200,
    response_body jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
