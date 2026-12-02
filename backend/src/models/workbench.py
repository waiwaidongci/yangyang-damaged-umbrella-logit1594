"""Umbrella state, workbench re-checks and claim-order queries."""
from uuid import uuid4

from psycopg.types.json import Jsonb


STATE = "run_id, umbrella_id, status, resolution, resolution_basis, updated_at"
ORDER = "id, run_id, submitted_by, request_key, checksum, created_at"
ITEM = ("id, order_id, run_id, umbrella_id, disposition, reading_snapshot, status, created_at")
RECHECK = ("id, run_id, umbrella_id, decided_by, decision, note, seen, reading_id, created_at")


def create_states(conn, run_id, states):
    for umbrella_id, status, resolution, basis in states:
        conn.execute(
            """INSERT INTO umbrella_states(run_id,umbrella_id,status,resolution,resolution_basis)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT (run_id,umbrella_id) DO NOTHING""",
            (run_id, umbrella_id, status, resolution, basis),
        )


def lock_state(conn, run_id, umbrella_id):
    return conn.execute(
        f"SELECT {STATE} FROM umbrella_states WHERE run_id=%s AND umbrella_id=%s FOR UPDATE",
        (run_id, umbrella_id),
    ).fetchone()


def state(conn, run_id, umbrella_id):
    return conn.execute(
        f"SELECT {STATE} FROM umbrella_states WHERE run_id=%s AND umbrella_id=%s",
        (run_id, umbrella_id),
    ).fetchone()


def states(conn, run_id):
    return conn.execute(
        f"SELECT {STATE} FROM umbrella_states WHERE run_id=%s ORDER BY umbrella_id", (run_id,),
    ).fetchall()


def update_state(conn, run_id, umbrella_id, status, resolution, basis):
    conn.execute(
        """UPDATE umbrella_states SET status=%s, resolution=%s, resolution_basis=%s, updated_at=now()
        WHERE run_id=%s AND umbrella_id=%s""",
        (status, resolution, basis, run_id, umbrella_id),
    )


def create_recheck(conn, run_id, umbrella_id, actor_id, decision, note, seen, reading_id):
    row = conn.execute(
        f"""INSERT INTO rechecks(id,run_id,umbrella_id,decided_by,decision,note,seen,reading_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING {RECHECK}""",
        (uuid4(), run_id, umbrella_id, actor_id, decision, note, Jsonb(seen), reading_id),
    ).fetchone()
    return row


def rechecks(conn, run_id, umbrella_id=None):
    if umbrella_id is None:
        return conn.execute(
            f"""SELECT r.*, u.username AS decided_by_name FROM rechecks r
            JOIN users u ON u.id=r.decided_by WHERE r.run_id=%s ORDER BY r.created_at,r.id""",
            (run_id,),
        ).fetchall()
    return conn.execute(
        f"""SELECT r.*, u.username AS decided_by_name FROM rechecks r
        JOIN users u ON u.id=r.decided_by
        WHERE r.run_id=%s AND r.umbrella_id=%s ORDER BY r.created_at,r.id""",
        (run_id, umbrella_id),
    ).fetchall()


def create_order(conn, run_id, actor_id, key, checksum):
    row = conn.execute(
        f"""INSERT INTO claim_orders(id,run_id,submitted_by,request_key,checksum)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT (run_id,submitted_by,request_key) DO NOTHING RETURNING {ORDER}""",
        (uuid4(), run_id, actor_id, key, checksum),
    ).fetchone()
    if row is not None:
        return row, True
    return order_by_key(conn, run_id, actor_id, key), False


def order_by_key(conn, run_id, actor_id, key):
    if key is None:
        return None
    return conn.execute(
        f"SELECT {ORDER} FROM claim_orders "
        "WHERE run_id=%s AND submitted_by=%s AND request_key=%s", (run_id, actor_id, key),
    ).fetchone()


def order(conn, run_id, order_id):
    return conn.execute(
        f"""SELECT o.id, o.run_id, o.submitted_by, o.request_key, o.checksum, o.created_at,
        u.username AS submitted_by_name
        FROM claim_orders o JOIN users u ON u.id=o.submitted_by
        WHERE o.run_id=%s AND o.id=%s""",
        (run_id, order_id),
    ).fetchone()


def orders(conn, run_id):
    return conn.execute(
        f"""SELECT o.id, o.run_id, o.submitted_by, o.request_key, o.checksum, o.created_at,
        u.username AS submitted_by_name
        FROM claim_orders o JOIN users u ON u.id=o.submitted_by
        WHERE o.run_id=%s ORDER BY o.created_at,o.id""",
        (run_id,),
    ).fetchall()


def create_item(conn, order_id, run_id, umbrella_id, disposition, snapshot):
    row = conn.execute(
        f"""INSERT INTO claim_items(id,order_id,run_id,umbrella_id,disposition,reading_snapshot)
        VALUES (%s,%s,%s,%s,%s,%s)
        ON CONFLICT (run_id,umbrella_id) DO NOTHING RETURNING {ITEM}""",
        (uuid4(), order_id, run_id, umbrella_id, disposition, Jsonb(snapshot)),
    ).fetchone()
    if row is not None:
        return row, True
    return item_for_umbrella(conn, run_id, umbrella_id), False


def item_for_umbrella(conn, run_id, umbrella_id):
    return conn.execute(
        f"SELECT {ITEM} FROM claim_items WHERE run_id=%s AND umbrella_id=%s",
        (run_id, umbrella_id),
    ).fetchone()


def items(conn, order_id):
    return conn.execute(
        f"SELECT {ITEM} FROM claim_items WHERE order_id=%s ORDER BY umbrella_id", (order_id,),
    ).fetchall()


def add_follow_up(conn, claim_item_id, measurement_id, reason, details):
    row = conn.execute(
        """INSERT INTO claim_follow_ups(id,claim_item_id,measurement_id,reason,details)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT (claim_item_id,measurement_id) DO NOTHING RETURNING id""",
        (uuid4(), claim_item_id, measurement_id, reason, Jsonb(details)),
    ).fetchone()
    return row is not None


def follow_ups(conn, claim_item_id):
    return conn.execute(
        """SELECT id, measurement_id, reason, details, created_at
        FROM claim_follow_ups WHERE claim_item_id=%s ORDER BY created_at,id""",
        (claim_item_id,),
    ).fetchall()


def mark_traced(conn, claim_item_id):
    conn.execute("UPDATE claim_items SET status='traced' WHERE id=%s", (claim_item_id,))
