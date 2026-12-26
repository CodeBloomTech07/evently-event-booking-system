from flask import Blueprint, jsonify, request
from backend.database.db import get_db_connection

seats = Blueprint("seats", __name__, url_prefix="/api")


# GET: List all sections and ticket prices for an event
@seats.route("/events/<int:event_id>/sections", methods=["GET"])
def get_sections(event_id):
    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                vs.section_id,
                vs.section_name,
                vs.section_code,
                vs.section_type,
                vs.capacity,
                COALESCE(esp.ticket_price, e.ticket_price) AS ticket_price,
                COUNT(s.seat_id) AS total_seats,
                SUM(s.status = 'available') AS available_seats,
                SUM(s.status = 'reserved') AS reserved_seats,
                SUM(s.status = 'booked') AS booked_seats
            FROM events e
            JOIN venue_sections vs
                ON vs.venue_id = e.venue_id
            LEFT JOIN event_section_prices esp
                ON esp.event_id = e.event_id
                AND esp.section_id = vs.section_id
            LEFT JOIN seats s
                ON s.event_id = e.event_id
                AND s.section_id = vs.section_id
            WHERE e.event_id = %s
            GROUP BY
                vs.section_id,
                vs.section_name,
                vs.section_code,
                vs.section_type,
                vs.capacity,
                esp.ticket_price,
                e.ticket_price
            ORDER BY vs.section_id
        """, (event_id,))

        result = cursor.fetchall()

        if not result:
            cursor.execute("""
                SELECT event_id
                FROM events
                WHERE event_id = %s
            """, (event_id,))

            if not cursor.fetchone():
                return jsonify({
                    "error": "Event not found"
                }), 404

        for section in result:
            for key in (
                "total_seats",
                "available_seats",
                "reserved_seats",
                "booked_seats"
            ):
                section[key] = int(section[key] or 0)

            section["ticket_price"] = float(
                section["ticket_price"]
            )

        return jsonify({
            "event_id": event_id,
            "sections": result
        }), 200

    except Exception:
        return jsonify({
            "error": "Could not fetch sections"
        }), 500

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()


# GET: List seats within a particular section
# Supports pagination:
# ?page=1&limit=100
@seats.route(
    "/events/<int:event_id>/sections/<int:section_id>/seats",
    methods=["GET"]
)
def get_section_seats(event_id, section_id):
    conn = None
    cursor = None

    try:
        # Read and validate pagination parameters
        page = request.args.get("page", default=1, type=int)
        limit = request.args.get("limit", default=100, type=int)

        if page is None or page < 1:
            return jsonify({
                "error": "Page must be a positive integer"
            }), 400

        if limit is None or limit < 1:
            return jsonify({
                "error": "Limit must be a positive integer"
            }), 400

        # Prevent excessively large responses
        limit = min(limit, 200)
        offset = (page - 1) * limit

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # Verify that the section belongs to this event's venue
        cursor.execute("""
            SELECT
                vs.section_id,
                vs.section_name,
                vs.section_code,
                vs.section_type
            FROM events e
            JOIN venue_sections vs
                ON vs.venue_id = e.venue_id
            WHERE e.event_id = %s
              AND vs.section_id = %s
        """, (event_id, section_id))

        section = cursor.fetchone()

        if not section:
            return jsonify({
                "error": "Event or section not found"
            }), 404

        # Fetch seats from the selected section only
        cursor.execute("""
            SELECT
                seat_id,
                seat_label,
                row_label,
                seat_number,
                seat_type,
                status
            FROM seats
            WHERE event_id = %s
              AND section_id = %s
            ORDER BY
                CAST(SUBSTRING(row_label, 2) AS UNSIGNED),
                seat_number
            LIMIT %s OFFSET %s
        """, (event_id, section_id, limit, offset))

        seat_records = cursor.fetchall()

        # Count total seats in this section
        cursor.execute("""
            SELECT COUNT(*) AS total
            FROM seats
            WHERE event_id = %s
              AND section_id = %s
        """, (event_id, section_id))

        total = cursor.fetchone()["total"]

        return jsonify({
            "event_id": event_id,
            "section": section,
            "page": page,
            "limit": limit,
            "total_seats": total,
            "total_pages": (total + limit - 1) // limit,
            "seats": seat_records
        }), 200

    except Exception:
        return jsonify({
            "error": "Could not fetch seats"
        }), 500

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()
