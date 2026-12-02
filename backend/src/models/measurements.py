"""Queries for measurement sheets and their scored readings."""
from uuid import uuid4

from psycopg.types.json import Jsonb


SHEET = "id, run_id, sheet, kind, checksum, request_key, submitted_by, created_at"
READING = ("id, run_id, sheet_id, umbrella_id, reading, donor_probability, recommendation, "
           "settled_by, settled_at, created_at")
JOINED = ("m.id, m.run_id, m.sheet_id, m.umbrella_id, m.reading, m.donor_probability, "
          "m.recommendation, m.settled_by, m.settled_at, m.created_at, s.sheet, s.kind")


def create_sheet(conn, run_id, sheet, kind, checksum, actor_id, key):
    row = conn.execute(
        f"""INSERT INTO measurement_sheets(id,run_id,sheet,kind,checksum,submitted_by,request_key)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (run_id,sheet) DO NOTHING RETURNING {SHEET}""",
        (uuid4(), run_id, sheet, kind, checksum, actor_id, key),
    ).fetchone()
    if row is not None:
        return row, True
    return sheet_by_name(conn, run_id, sheet), False


def sheet_by_name(conn, run_id, sheet):
    return conn.execute(
        f"SELECT {SHEET} FROM measurement_sheets WHERE run_id=%s AND sheet=%s", (run_id, sheet),
    ).fetchone()


def sheet_by_key(conn, run_id, actor_id, key):
    if key is None:
        return None
    return conn.execute(
        f"SELECT {SHEET} FROM measurement_sheets "
        "WHERE run_id=%s AND submitted_by=%s AND request_key=%s", (run_id, actor_id, key),
    ).fetchone()


def sheets(conn, run_id):
    return conn.execute(
        f"SELECT {SHEET} FROM measurement_sheets WHERE run_id=%s ORDER BY created_at,id", (run_id,),
    ).fetchall()


def insert_reading(conn, run_id, sheet_id, umbrella_id, reading, probability, rec, commit=None):
    if commit is None:
        row = conn.execute(
            f"""INSERT INTO measurements(id,run_id,sheet_id,umbrella_id,reading,donor_probability,recommendation)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (sheet_id,umbrella_id) DO NOTHING RETURNING {READING}""",
            (uuid4(), run_id, sheet_id, umbrella_id, Jsonb(reading), probability, rec),
        ).fetchone()
        if row is not None:
            return row, True
        return reading_for_sheet(conn, sheet_id, umbrella_id), False
    row = conn.execute(
        f"""INSERT INTO measurements(id,run_id,sheet_id,umbrella_id,reading,donor_probability,recommendation)
        VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING {READING}""",
        (uuid4(), run_id, sheet_id, umbrella_id, Jsonb(reading), probability, rec),
    ).fetchone()
    return row, True


def reading_for_sheet(conn, sheet_id, umbrella_id):
    return conn.execute(
        f"SELECT {READING} FROM measurements WHERE sheet_id=%s AND umbrella_id=%s",
        (sheet_id, umbrella_id),
    ).fetchone()


def readings_for(conn, run_id, umbrella_id):
    return conn.execute(
        f"""SELECT {JOINED} FROM measurements m
        JOIN measurement_sheets s ON s.id=m.sheet_id
        WHERE m.run_id=%s AND m.umbrella_id=%s ORDER BY m.created_at,m.id""",
        (run_id, umbrella_id),
    ).fetchall()


def readings_by_umbrella(conn, run_id):
    """All readings for a run, grouped by umbrella identifier."""
    grouped = {}
    for row in conn.execute(
        f"""SELECT {JOINED} FROM measurements m
        JOIN measurement_sheets s ON s.id=m.sheet_id
        WHERE m.run_id=%s ORDER BY m.umbrella_id,m.created_at,m.id""", (run_id,),
    ).fetchall():
        grouped.setdefault(row["umbrella_id"], []).append(row)
    return grouped


def intake_readings(conn, run_id):
    return conn.execute(
        f"""SELECT {JOINED} FROM measurements m
        JOIN measurement_sheets s ON s.id=m.sheet_id
        WHERE m.run_id=%s AND s.kind='intake' ORDER BY m.umbrella_id""", (run_id,),
    ).fetchall()


def settle(conn, run_id, umbrella_id, recheck_id):
    conn.execute(
        """UPDATE measurements SET settled_by=%s, settled_at=now()
        WHERE run_id=%s AND umbrella_id=%s AND settled_at IS NULL""",
        (recheck_id, run_id, umbrella_id),
    )
