import secrets
from decimal import Decimal
from flask import Blueprint, jsonify, request, session
from backend.database.db import get_db_connection

payments = Blueprint("payments", __name__, url_prefix="/api")

@payments.route("/payments/checkout", methods=["POST"])
def checkout():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Please sign in before checkout."}), 401
    data = request.get_json(silent=True) or {}
    event_id = data.get("event_id")
    tokens = data.get("hold_tokens")
    method = data.get("payment_method")
    outcome = data.get("simulate_result", "success")
    if not isinstance(event_id, int) or isinstance(event_id, bool):
        return jsonify({"error": "A valid event is required."}), 400
    if not isinstance(tokens, list) or not 1 <= len(tokens) <= 10 or not all(isinstance(x, str) for x in tokens) or len(set(tokens)) != len(tokens):
        return jsonify({"error": "Select between 1 and 10 unique seats."}), 400
    if method not in ("upi", "card", "wallet") or outcome not in ("success", "failed"):
        return jsonify({"error": "Invalid demo payment selection."}), 400

    conn = cursor = None
    try:
        conn = get_db_connection()
        conn.start_transaction()
        cursor = conn.cursor(dictionary=True)
        marks = ",".join(["%s"] * len(tokens))
        # Identify seats, then lock seats in ascending order before locking holds.
        cursor.execute(f"SELECT seat_id FROM seat_holds WHERE hold_token IN ({marks}) AND user_id=%s AND event_id=%s", (*tokens, user_id, event_id))
        initial = cursor.fetchall()
        if len(initial) != len(tokens):
            conn.rollback()
            return jsonify({"error": "One or more seat holds are invalid. Please select your seats again."}), 409
        seat_ids = sorted(row["seat_id"] for row in initial)
        seat_marks = ",".join(["%s"] * len(seat_ids))
        cursor.execute(f"SELECT seat_id,status FROM seats WHERE seat_id IN ({seat_marks}) ORDER BY seat_id FOR UPDATE", tuple(seat_ids))
        locked_seats = cursor.fetchall()
        cursor.execute(f"""SELECT h.hold_id,h.hold_token,h.seat_id,h.event_id,h.user_id,h.hold_status,
                                  (h.expires_at > NOW()) AS not_expired,
                                  s.seat_label,s.status AS seat_status,
                                  COALESCE(esp.ticket_price,e.ticket_price) AS unit_price
                           FROM seat_holds h JOIN seats s ON s.seat_id=h.seat_id
                           JOIN events e ON e.event_id=h.event_id
                           LEFT JOIN event_section_prices esp ON esp.event_id=e.event_id AND esp.section_id=s.section_id
                           WHERE h.hold_token IN ({marks}) ORDER BY h.seat_id FOR UPDATE""", tuple(tokens))
        holds = cursor.fetchall()
        if len(holds) != len(tokens) or any(h["user_id"] != user_id or h["event_id"] != event_id or h["hold_status"] != "active" or not h["not_expired"] or h["seat_status"] != "reserved" for h in holds):
            conn.rollback()
            return jsonify({"error": "A seat hold expired or is no longer valid. Please choose seats again."}), 409
        total = sum((Decimal(str(h["unit_price"])) for h in holds), Decimal("0.00"))
        cursor.execute("INSERT INTO bookings (user_id,event_id,booking_status,total_amount) VALUES (%s,%s,'pending_payment',%s)", (user_id,event_id,total))
        booking_id = cursor.lastrowid
        txn = "DEMO-" + secrets.token_hex(10).upper()
        pay_status = "success" if outcome == "success" else "failed"
        cursor.execute("INSERT INTO payments (booking_id,amount,payment_method,payment_status,transaction_ref) VALUES (%s,%s,%s,%s,%s)", (booking_id,total,method,pay_status,txn))
        if outcome == "failed":
            cursor.execute("UPDATE bookings SET booking_status='payment_failed' WHERE booking_id=%s", (booking_id,))
            cursor.execute(f"UPDATE seat_holds SET hold_status='released' WHERE hold_token IN ({marks})", tuple(tokens))
            cursor.execute(f"UPDATE seats SET status='available' WHERE seat_id IN ({seat_marks}) AND status='reserved'", tuple(seat_ids))
            conn.commit()
            return jsonify({"message":"Demo payment was declined. No tickets were issued.","booking_id":booking_id,"amount":float(total),"payment_status":"failed","transaction_ref":txn}), 402

        cursor.execute("UPDATE bookings SET booking_status='confirmed' WHERE booking_id=%s", (booking_id,))
        ticket_rows = []
        for h in holds:
            cursor.execute("INSERT INTO booking_details (booking_id,seat_id) VALUES (%s,%s)", (booking_id,h["seat_id"]))
            detail_id = cursor.lastrowid
            ticket_code = "EVT-" + secrets.token_hex(6).upper()
            cursor.execute("INSERT INTO tickets (detail_id,ticket_code,ticket_status) VALUES (%s,%s,'valid')", (detail_id,ticket_code))
            ticket_rows.append({"seat_label":h["seat_label"],"ticket_code":ticket_code,"price":float(h["unit_price"])})
        cursor.execute(f"UPDATE seat_holds SET hold_status='converted' WHERE hold_token IN ({marks})", tuple(tokens))
        conn.commit()
        return jsonify({"message":"Demo payment successful. Your tickets are confirmed.","booking_id":booking_id,"amount":float(total),"payment_status":"success","payment_method":method,"transaction_ref":txn,"tickets":ticket_rows}), 201
    except Exception as exc:
        if conn:
            conn.rollback()
        print("Checkout error:", repr(exc))
        return jsonify({"error":"Checkout could not be completed. Please retry."}), 500
    finally:
        if cursor: cursor.close()
        if conn: conn.close()

@payments.route("/bookings/my", methods=["GET"])
def my_bookings():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error":"Please sign in."}), 401
    conn = cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("""SELECT b.booking_id,b.booking_time,b.booking_status,b.total_amount,
                                 e.event_name,e.event_date,v.venue_name,p.payment_method,p.payment_status,p.transaction_ref,
                                 s.seat_label,t.ticket_code,t.ticket_status
                          FROM bookings b JOIN events e ON e.event_id=b.event_id
                          JOIN venues v ON v.venue_id=e.venue_id
                          LEFT JOIN payments p ON p.booking_id=b.booking_id
                          LEFT JOIN booking_details bd ON bd.booking_id=b.booking_id
                          LEFT JOIN seats s ON s.seat_id=bd.seat_id
                          LEFT JOIN tickets t ON t.detail_id=bd.detail_id
                          WHERE b.user_id=%s ORDER BY b.booking_time DESC, b.booking_id DESC""", (user_id,))
        rows = cursor.fetchall()
        grouped = {}
        for row in rows:
            key = row["booking_id"]
            if key not in grouped:
                grouped[key] = {k: row[k] for k in ("booking_id","booking_time","booking_status","total_amount","event_name","event_date","venue_name","payment_method","payment_status","transaction_ref")}
                grouped[key]["total_amount"] = float(grouped[key]["total_amount"])
                grouped[key]["tickets"] = []
            if row["seat_label"]:
                grouped[key]["tickets"].append({"seat_label":row["seat_label"],"ticket_code":row["ticket_code"],"ticket_status":row["ticket_status"]})
        return jsonify({"bookings":list(grouped.values())})
    except Exception as exc:
        print("Booking history error:", repr(exc))
        return jsonify({"error":"Could not load booking history."}), 500
    finally:
        if cursor: cursor.close()
        if conn: conn.close()
