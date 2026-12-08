CREATE TABLE rental_hulls (
    code text PRIMARY KEY, profile text NOT NULL,
    cavity_width_mm integer NOT NULL CHECK(cavity_width_mm>0),
    bracket_pitch_mm integer NOT NULL CHECK(bracket_pitch_mm>0)
);
CREATE TABLE seat_pads (
    code text PRIMARY KEY,
    width_mm integer NOT NULL CHECK(width_mm>0), bracket_pitch_mm integer NOT NULL CHECK(bracket_pitch_mm>0)
);
CREATE TABLE pressure_references (
    ref text PRIMARY KEY, profile text NOT NULL,
    load_state text NOT NULL CHECK(load_state IN ('empty','loaded')),
    meter_points double precision[] NOT NULL CHECK(cardinality(meter_points)=6)
);
