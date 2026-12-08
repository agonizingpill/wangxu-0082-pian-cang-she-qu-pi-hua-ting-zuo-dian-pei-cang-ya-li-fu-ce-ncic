"""Synthetic bench pressure fields; no vessel safety certification data."""


def seed_retest_fleet(conn):
    """24 physical pads with 配案 records for paired 180-degree retest batches."""
    for i in range(24):
        pad_code = f"PAD-R{i + 1:02d}"
        fitting_code = f"FIT-RT-{i + 1:02d}"
        width = 356 + i  # 356..379 mm, all inside KAYAK-BR7's 380 mm cavity
        conn.execute(
            "INSERT INTO seat_pads(code,width_mm,bracket_pitch_mm) VALUES (%s,%s,154) "
            "ON CONFLICT DO NOTHING", (pad_code, width),
        )
        conn.execute(
            "INSERT INTO seat_fittings(code,hull,pad) VALUES (%s,'KAYAK-BR7',%s) "
            "ON CONFLICT DO NOTHING", (fitting_code, pad_code),
        )


def seed(conn):
    conn.execute(
        "INSERT INTO rental_hulls(code,profile,cavity_width_mm,bracket_pitch_mm) "
        "VALUES ('KAYAK-BR7','SEAT-DECK',380,154),('KAYAK-BR8','SEAT-DECK',382,155) "
        "ON CONFLICT DO NOTHING"
    )
    conn.execute(
        "INSERT INTO seat_pads(code,width_mm,bracket_pitch_mm) VALUES ('PAD-L12',365,154),"
        "('PAD-BIG',428,154),('PAD-SECOND',371,156) ON CONFLICT DO NOTHING"
    )
    seed_retest_fleet(conn)
    for state,base in (("empty",[6,5,6,5,5,6]),("loaded",[120,114,138,132,111,107])):
        for i in range(24):
            a=(i%7-3)*.52
            b=(i*5%11-5)*.37
            noise=[a,b,a+b,-a+b,a-b,-a] if state=="empty" else [a*3,b*4,(a+b)*3,(-a+b)*3,(a-b)*3,-a*4]
            points=[round(x+y,3) for x,y in zip(base,noise,strict=True)]
            conn.execute("INSERT INTO pressure_references(ref,profile,load_state,meter_points) "
                         "VALUES (%s,'SEAT-DECK',%s,%s) ON CONFLICT DO NOTHING",(f"PAD-{state.upper()}-{i+1:02}",state,points))
