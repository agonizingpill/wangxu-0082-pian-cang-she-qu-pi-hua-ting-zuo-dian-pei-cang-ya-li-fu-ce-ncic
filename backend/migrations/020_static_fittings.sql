CREATE TABLE seat_fittings (
    code text PRIMARY KEY, hull text NOT NULL REFERENCES rental_hulls(code),
    pad text NOT NULL REFERENCES seat_pads(code),
    phase text NOT NULL DEFAULT 'setup' CHECK(phase IN ('setup','queued','assessed','loaned','returned'))
);
CREATE TABLE pressure_trials (
    fitting text NOT NULL REFERENCES seat_fittings(code),
    load_state text NOT NULL CHECK(load_state IN ('empty','loaded')),
    tray_ref text NOT NULL UNIQUE,
    load_kg integer NOT NULL CHECK(load_kg>=0), level_delta_mm integer NOT NULL,
    brackets_latched boolean NOT NULL,
    meter_points double precision[] NOT NULL CHECK(cardinality(meter_points)=6),
    witnessed_by text NOT NULL REFERENCES users(username),
    PRIMARY KEY(fitting,load_state),
    CHECK((load_kg=0)=(load_state='empty'))
);
CREATE TABLE pressure_fits (
    fitting text NOT NULL, load_state text NOT NULL,
    reconstructed double precision[] NOT NULL CHECK(cardinality(reconstructed)=6),
    kernel_axes double precision[] NOT NULL CHECK(cardinality(kernel_axes)=3),
    relative_residual double precision NOT NULL CHECK(relative_residual>=0),
    maximum_residual double precision NOT NULL CHECK(maximum_residual>0),
    training_digest text NOT NULL CHECK(length(training_digest)=64),
    PRIMARY KEY(fitting,load_state), FOREIGN KEY(fitting,load_state) REFERENCES pressure_trials(fitting,load_state)
);
