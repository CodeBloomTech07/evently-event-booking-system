import os
from dotenv import load_dotenv
from flask import Flask, jsonify
from flask_cors import CORS

load_dotenv("backend/.env")
from backend.database.db import get_db_connection
from backend.routes.auth import auth
from backend.routes.seats import seats
from backend.routes.holds import holds
from backend.routes.payments import payments

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY") or "change-this-development-secret"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = False
CORS(app, supports_credentials=True, origins=["http://localhost:5173", "http://127.0.0.1:5173"])
app.register_blueprint(auth)
app.register_blueprint(seats)
app.register_blueprint(holds)
app.register_blueprint(payments)

@app.route("/")
def home():
    return jsonify({"message":"Event Booking API is running!"})

@app.route("/api/events")
def get_events():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""SELECT e.event_id,e.event_name,e.event_date,e.category,e.status,v.venue_name,v.city
                          FROM events e JOIN venues v ON e.venue_id=v.venue_id ORDER BY e.event_date""")
        return jsonify(cursor.fetchall())
    finally:
        cursor.close(); conn.close()

if __name__ == "__main__":
    app.run(debug=True, port=5000)
