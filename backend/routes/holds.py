import secrets

from flask import Blueprint, jsonify, request, session
from backend.database.db import get_db_connection

holds = Blueprint("holds", __name__, url_prefix="/api")


# Internal helper: expire overdue holds for an event
def expire_event_holds(conn, cursor, event_id):
    # Find candidate expired holds.
    # We recheck each one after acquiring its locks.
    cursor.execute("""
        SELECT hold_id
        FROM seat_holds
        WHERE event_id = %s
          AND hold_status = 'active'
          AND expires_at <= NOW()
        ORDER BY seat_id
    """, (event_id,))

    expired_candidates = cursor.fetchall()

    for candidate in expired_candidates:
        hold_id = candidate["hold_id"]

        # Read the seat ID before acquiring locks
        cursor.execute("""
            SELECT seat_id
            FROM seat_holds
            WHERE hold_id = %s
        """, (hold_id,))

        initial_hold = cursor.fetchone()

        if not initial_hold:
            continue

        seat_id = initial_hold["seat_id"]

        # Always lock the seat before the hold
        cursor.execute("""
            SELECT status
            FROM seats
            WHERE seat_id = %s
            FOR UPDATE
        """, (seat_id,))

        seat = cursor.fetchone()

        # Lock and recheck the hold
        cursor.execute("""
            SELECT
                hold_id,
                hold_status,
                expires_at,
                expires_at <= NOW() AS is_expired
            FROM seat_holds
            WHERE hold_id = %s
              AND event_id = %s
            FOR UPDATE
        """, (hold_id, event_id))
        hold = cursor.fetchone()

        if not hold:
            continue

        # Recheck expiry because another transaction may have changed it
        if hold["hold_status"] == "active" and hold["is_expired"]:
            cursor.execute("""
                UPDATE seat_holds
                SET hold_status = 'expired'
                WHERE hold_id = %s
            """, (hold_id,))

            if seat and seat["status"] == "reserved":
                cursor.execute("""
                    UPDATE seats
                    SET status = 'available'
                    WHERE seat_id = %s
                """, (seat_id,))


# POST: Create a five-minute seat hold
@holds.route("/holds", methods=["POST"])
def create_hold():
    user_id = session.get("user_id")

    if not user_id:
        return jsonify({
            "error": "Please log in before selecting a seat"
        }), 401

    data = request.get_json(silent=True) or {}

    event_id = data.get("event_id")
    seat_id = data.get("seat_id")

    if (
        not isinstance(event_id, int)
        or isinstance(event_id, bool)
        or not isinstance(seat_id, int)
        or isinstance(seat_id, bool)
    ):
        return jsonify({
            "error": "Valid event_id and seat_id are required"
        }), 400

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        # Lock the seat first
        cursor.execute("""
            SELECT
                s.seat_id,
                s.status AS seat_status,
                e.status AS event_status
            FROM seats s
            JOIN events e ON e.event_id = s.event_id
            WHERE s.seat_id = %s
              AND s.event_id = %s
            FOR UPDATE
        """, (seat_id, event_id))

        seat = cursor.fetchone()

        if not seat:
            conn.rollback()
            return jsonify({
                "error": "Seat not found for this event"
            }), 404

        if seat["event_status"] == "cancelled":
            conn.rollback()
            return jsonify({
                "error": "This event has been cancelled"
            }), 409

        if seat["seat_status"] == "booked":
            conn.rollback()
            return jsonify({
                "error": "This seat is already booked"
            }), 409

        # Check for an existing hold
        cursor.execute("""
            SELECT
                hold_id,
                user_id,
                hold_token,
                hold_status,
                expires_at,
                expires_at > NOW() AS is_active
            FROM seat_holds
            WHERE seat_id = %s
            FOR UPDATE
        """, (seat_id,))

        existing_hold = cursor.fetchone()

        if existing_hold:
            if (
                existing_hold["hold_status"] == "active"
                and existing_hold["is_active"]
            ):
                if existing_hold["user_id"] == user_id:
                    conn.commit()
                    return jsonify({
                        "message": "You already hold this seat",
                        "hold_token": existing_hold["hold_token"],
                        "expires_at": str(existing_hold["expires_at"])
                    }), 200

                conn.rollback()
                return jsonify({
                    "error": "This seat is temporarily reserved by another customer"
                }), 409

            # Remove old inactive or expired hold.
            # The table has a UNIQUE constraint on seat_id.
            cursor.execute("""
                DELETE FROM seat_holds
                WHERE hold_id = %s
            """, (existing_hold["hold_id"],))

        # Recover a stale reserved status
        if seat["seat_status"] == "reserved":
            cursor.execute("""
                UPDATE seats
                SET status = 'available'
                WHERE seat_id = %s
                  AND status = 'reserved'
            """, (seat_id,))

        hold_token = secrets.token_urlsafe(32)

        # Insert a new five-minute hold
        cursor.execute("""
            INSERT INTO seat_holds (
                event_id,
                seat_id,
                user_id,
                hold_token,
                held_at,
                expires_at,
                hold_status
            )
            VALUES (
                %s,
                %s,
                %s,
                %s,
                NOW(),
                DATE_ADD(NOW(), INTERVAL 5 MINUTE),
                'active'
            )
        """, (event_id, seat_id, user_id, hold_token))

        # Mark the seat as reserved
        cursor.execute("""
            UPDATE seats
            SET status = 'reserved'
            WHERE seat_id = %s
        """, (seat_id,))

        cursor.execute("""
            SELECT expires_at
            FROM seat_holds
            WHERE hold_token = %s
        """, (hold_token,))

        expiry = cursor.fetchone()["expires_at"]

        conn.commit()

        return jsonify({
            "message": "Seat reserved for five minutes",
            "hold_token": hold_token,
            "event_id": event_id,
            "seat_id": seat_id,
            "expires_at": str(expiry)
        }), 201

    except Exception:
        if conn:
            conn.rollback()

        return jsonify({
            "error": "Could not reserve seat"
        }), 500

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()


# POST: Release a customer's temporary seat hold
@holds.route("/holds/<string:hold_token>/release", methods=["POST"])
def release_hold(hold_token):
    user_id = session.get("user_id")

    if not user_id:
        return jsonify({
            "error": "Please log in first"
        }), 401

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        # Identify the seat associated with the hold
        cursor.execute("""
            SELECT seat_id
            FROM seat_holds
            WHERE hold_token = %s
        """, (hold_token,))

        initial_hold = cursor.fetchone()

        if not initial_hold:
            conn.rollback()
            return jsonify({
                "error": "Hold not found"
            }), 404

        # Lock seat first
        cursor.execute("""
            SELECT status
            FROM seats
            WHERE seat_id = %s
            FOR UPDATE
        """, (initial_hold["seat_id"],))

        seat = cursor.fetchone()

        if not seat:
            conn.rollback()
            return jsonify({
                "error": "Seat not found"
            }), 404

        # Lock and verify the hold
        cursor.execute("""
            SELECT
                hold_id,
                seat_id,
                user_id,
                hold_status
            FROM seat_holds
            WHERE hold_token = %s
            FOR UPDATE
        """, (hold_token,))

        hold = cursor.fetchone()

        if not hold or hold["user_id"] != user_id:
            conn.rollback()
            return jsonify({
                "error": "Hold not found"
            }), 404

        if hold["hold_status"] != "active":
            conn.rollback()
            return jsonify({
                "error": "This hold is no longer active"
            }), 409

        # Mark hold as released
        cursor.execute("""
            UPDATE seat_holds
            SET hold_status = 'released'
            WHERE hold_id = %s
        """, (hold["hold_id"],))

        # Make the seat available
        if seat["status"] == "reserved":
            cursor.execute("""
                UPDATE seats
                SET status = 'available'
                WHERE seat_id = %s
            """, (hold["seat_id"],))

        conn.commit()

        return jsonify({
            "message": "Seat hold released successfully",
            "seat_id": hold["seat_id"]
        }), 200

    except Exception:
        if conn:
            conn.rollback()

        return jsonify({
            "error": "Could not release seat"
        }), 500

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()


# GET: Event availability, with expired holds cleaned up first
@holds.route("/events/<int:event_id>/availability", methods=["GET"])
def get_event_availability(event_id):
    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)

        # Expire overdue holds and release their seats
        expire_event_holds(conn, cursor, event_id)

        # Get current seat availability
        cursor.execute("""
            SELECT
                e.event_id,
                e.event_name,
                e.status AS event_status,
                COUNT(s.seat_id) AS total_seats,
                COALESCE(SUM(s.status = 'available'), 0)
                    AS available_seats,
                COALESCE(SUM(s.status = 'reserved'), 0)
                    AS reserved_seats,
                COALESCE(SUM(s.status = 'booked'), 0)
                    AS booked_seats
            FROM events e
            LEFT JOIN seats s ON s.event_id = e.event_id
            WHERE e.event_id = %s
            GROUP BY
                e.event_id,
                e.event_name,
                e.status
        """, (event_id,))

        result = cursor.fetchone()

        if not result:
            conn.rollback()
            return jsonify({
                "error": "Event not found"
            }), 404

        for key in (
            "total_seats",
            "available_seats",
            "reserved_seats",
            "booked_seats"
        ):
            result[key] = int(result[key] or 0)

        conn.commit()

        return jsonify(result), 200

    except Exception:
        if conn:
            conn.rollback()

        return jsonify({
            "error": "Could not fetch event availability"
        }), 500

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()
