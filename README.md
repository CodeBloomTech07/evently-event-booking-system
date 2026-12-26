# Evently — Event Booking and Smart Seat Allocation System

Evently is a database-driven event booking application built using React, Flask, and MariaDB. Users can explore events, view seat availability, reserve seats, and simulate payments through a web interface.

## Features

- User registration and login
- Event browsing and seat availability
- Section-based seat allocation
- Dynamic section pricing
- Seat reservation and temporary holds
- Simulated payment workflow
- Booking and ticket management
- Database triggers for validation, auditing, and availability updates
- Stored procedure for event seat generation
- Frontend synchronization with the MariaDB-backed API

## Technology Stack

- Frontend: React, Vite, JavaScript, CSS
- Backend: Python, Flask, Flask-CORS
- Database: MariaDB, SQL
- Connectivity: MySQL Connector/Python
- Authentication: Bcrypt, Flask sessions

## Database Design

The event_booking database contains 12 tables:

users, venues, events, venue_sections, event_section_prices, seats, seat_holds, bookings, booking_details, payments, tickets, booking_audit.

It includes database triggers and the stored procedure sp_generate_event_seats.

The database schema is provided in database/schema.sql.

## Project Structure

- backend/ — Flask application, database connection, and API routes
- database/ — MariaDB schema
- frontend-build/ — React frontend source and Vite configuration
- spa_server.py — Local frontend server
- requirements.txt — Python dependencies

## Run Locally

### 1. Clone the repository

    git clone https://github.com/CodeBloomTech07/evently-event-booking-system.git
    cd event-booking-mariadb

### 2. Create the database

Start MariaDB and create the database:

    sudo service mariadb start

In the MariaDB client, execute:

    CREATE DATABASE event_booking;

Import the schema from the project directory:

    mariadb -u YOUR_DATABASE_USER -p event_booking < database/schema.sql

### 3. Configure the backend

    cp backend/.env.example backend/.env

Edit backend/.env with your local MariaDB credentials.

### 4. Install backend dependencies

    python3 -m venv venv
    source venv/bin/activate
    pip install -r requirements.txt

### 5. Start the Flask backend

    python -m flask --app backend.app run --debug --host 0.0.0.0

Backend: http://localhost:5000

### 6. Build the frontend

In another terminal:

    cd frontend-build
    npm install
    npm run build

### 7. Start the frontend

From the project root:

    python3 spa_server.py

Frontend: http://localhost:5173

## Notes

- This is a locally run project, not a deployed website.
- Payment processing is simulated. No real payments are made.
- The schema export does not contain private user or booking records.
- Database credentials must remain in the local .env file and must not be committed.

## Author

Kusumitha BS

Computer Science and Engineering Undergraduate
