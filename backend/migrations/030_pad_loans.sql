CREATE TABLE pad_loans (
    fitting text PRIMARY KEY REFERENCES seat_fittings(code),
    hull text NOT NULL REFERENCES rental_hulls(code), pad text NOT NULL REFERENCES seat_pads(code),
    ticket text NOT NULL UNIQUE, approved_by text NOT NULL REFERENCES users(username),
    return_ticket text UNIQUE, received_by text REFERENCES users(username),
    CHECK((return_ticket IS NULL)=(received_by IS NULL))
);
CREATE UNIQUE INDEX active_hull_pad ON pad_loans(hull) WHERE return_ticket IS NULL;
CREATE UNIQUE INDEX active_pad_record ON pad_loans(pad) WHERE return_ticket IS NULL;
