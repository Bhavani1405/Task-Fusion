# app.py
# NexusBoard – Real-Time Kanban with Flask, SQLAlchemy, Flask-Login & SocketIO
# Requirements: flask, flask_sqlalchemy, flask_login, flask_socketio, eventlet, werkzeug

import os
import json
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_user, logout_user, login_required, current_user, UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from config import Config
from flask_socketio import SocketIO, join_room, leave_room

# ------------------ APP SETUP ------------------
app = Flask(__name__)
app.config.from_object(Config)
db = SQLAlchemy(app)

# Use eventlet for async real-time communication
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="eventlet")

login_manager = LoginManager(app)
login_manager.login_view = "login"

# ------------------ MANY-TO-MANY TABLE ------------------
board_collaborators = db.Table(
    "board_collaborators",
    db.Column("board_id", db.Integer, db.ForeignKey("board.id", ondelete="CASCADE"), primary_key=True),
    db.Column("user_id", db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
)

# ------------------ MODELS ------------------
class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    date_created = db.Column(db.DateTime, default=datetime.utcnow)
    boards = db.relationship("Board", backref="owner", lazy=True, cascade="all, delete")


class Board(db.Model):
    __tablename__ = "board"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    date_created = db.Column(db.DateTime, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    lists = db.relationship("List", backref="board", cascade="all, delete", lazy=True)
    collaborators = db.relationship("User", secondary=board_collaborators, backref="shared_boards", lazy="subquery")


class List(db.Model):
    __tablename__ = "list"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    deadline = db.Column(db.Date, nullable=True)
    board_id = db.Column(db.Integer, db.ForeignKey("board.id", ondelete="CASCADE"), nullable=False)
    cards = db.relationship("Card", backref="list", cascade="all, delete", lazy=True, order_by="Card.position")


class Card(db.Model):
    __tablename__ = "card"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(500), nullable=False)
    description = db.Column(db.Text, nullable=True)
    position = db.Column(db.Integer, default=0)
    date_created = db.Column(db.DateTime, default=datetime.utcnow)
    list_id = db.Column(db.Integer, db.ForeignKey("list.id", ondelete="CASCADE"), nullable=False)
    deadline = db.Column(db.Date, nullable=True)

# ------------------ LOGIN MANAGEMENT ------------------
@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ------------------ ROUTES ------------------
@app.route("/")
def home():
    return redirect(url_for("login"))

# ------------------ AUTH ------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        uname = request.form["username"].strip()
        pwd = request.form["password"]
        if User.query.filter_by(username=uname).first():
            flash("Username already exists!")
            return redirect(url_for("register"))
        hashed = generate_password_hash(pwd)
        user = User(username=uname, password=hashed)
        db.session.add(user)
        db.session.commit()
        flash("Registration successful! Please login.")
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        uname = request.form["username"].strip()
        pwd = request.form["password"]
        user = User.query.filter_by(username=uname).first()
        if user and check_password_hash(user.password, pwd):
            login_user(user)
            return redirect(url_for("dashboard"))
        flash("Invalid credentials!")
    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been logged out.")
    return redirect(url_for("login"))

# ------------------ DASHBOARD ------------------
@app.route("/dashboard")
@login_required
def dashboard():
    owned = Board.query.filter_by(user_id=current_user.id).all()
    shared = current_user.shared_boards
    boards = owned + shared
    return render_template("dashboard.html", boards=boards)

# ------------------ BOARD CRUD ------------------
@app.route("/create_board", methods=["POST"])
@login_required
def create_board():
    name = request.form["board_name"].strip()
    new_board = Board(name=name, user_id=current_user.id)
    db.session.add(new_board)
    db.session.commit()
    socketio.emit("refresh_dashboard", {})
    flash("✅ Board created successfully!")
    return redirect(url_for("dashboard"))


@app.route("/update_board/<int:board_id>", methods=["POST"])
@login_required
def update_board(board_id):
    board = Board.query.get_or_404(board_id)
    if board.owner.id != current_user.id:
        flash("⚠️ Unauthorized action.")
        return redirect(url_for("dashboard"))
    board.name = request.form["board_name"].strip()
    db.session.commit()
    socketio.emit("refresh_dashboard", {})
    flash("✅ Board renamed successfully!")
    return redirect(url_for("dashboard"))


@app.route("/delete_board/<int:board_id>", methods=["POST"])
@login_required
def delete_board(board_id):
    board = Board.query.get_or_404(board_id)
    if board.owner.id != current_user.id:
        flash("⚠️ Unauthorized action.")
        return redirect(url_for("dashboard"))
    db.session.delete(board)
    db.session.commit()
    socketio.emit("refresh_dashboard", {})
    flash("🗑️ Board deleted successfully!")
    return redirect(url_for("dashboard"))

# ------------------ BOARD VIEW ------------------
@app.route("/board/<int:board_id>")
@login_required
def view_board(board_id):
    board = Board.query.get_or_404(board_id)
    if board.owner.id != current_user.id and current_user not in board.collaborators:
        flash("Access denied.")
        return redirect(url_for("dashboard"))

    lists = List.query.filter_by(board_id=board.id).order_by(List.id.asc()).all()
    for lst in lists:
        lst.cards.sort(key=lambda c: c.position)

    if request.args.get("ajax") == "1":
        return render_template("_kanban_partial.html", board=board, lists=lists)
    return render_template("board.html", board=board, lists=lists)

# ------------------ ANALYTICS ------------------
@app.route("/analytics/<int:board_id>")
@login_required
def analytics(board_id):
    board = Board.query.get_or_404(board_id)
    if board.owner.id != current_user.id and current_user not in board.collaborators:
        flash("Access denied.")
        return redirect(url_for("dashboard"))

    lists = List.query.filter_by(board_id=board.id).all()
    total_cards = sum(len(lst.cards) for lst in lists)
    analytics_data = []
    for lst in lists:
        count = len(lst.cards)
        percent = round((count / total_cards) * 100, 2) if total_cards > 0 else 0
        analytics_data.append({"list": lst.name, "count": count, "percent": percent})

    return render_template(
        "analytics.html",
        board=board,
        total_cards=total_cards,
        collaborators_count=len(board.collaborators),
        analytics_data=analytics_data
    )

# ------------------ COLLABORATORS ------------------
@app.route("/add_collaborator/<int:board_id>", methods=["POST"])
@login_required
def add_collaborator(board_id):
    board = Board.query.get_or_404(board_id)
    if board.owner.id != current_user.id:
        flash("Only board owners can add collaborators.")
        return redirect(url_for("view_board", board_id=board_id))

    username = request.form["username"].strip()
    user = User.query.filter_by(username=username).first()
    if not user:
        flash("❌ User not found!")
    elif user == board.owner or user in board.collaborators:
        flash("⚠️ User is already a collaborator or owner.")
    else:
        board.collaborators.append(user)
        db.session.commit()
        flash(f"✅ {username} added as collaborator!")
        socketio.emit("refresh_board", {"board_id": board_id}, room=f"board_{board_id}")
    return redirect(url_for("view_board", board_id=board_id))

# ------------------ LIST CRUD ------------------
@app.route("/add_list/<int:board_id>", methods=["POST"])
@login_required
def add_list(board_id):
    name = request.form["list_name"].strip()
    deadline_str = request.form.get("deadline", "").strip()
    deadline_date = None
    if deadline_str:
        try:
            deadline_date = datetime.strptime(deadline_str, "%Y-%m-%d").date()
        except ValueError:
            flash("⚠️ Invalid deadline format. Use YYYY-MM-DD.")
            return redirect(url_for("view_board", board_id=board_id))

    new_list = List(name=name, board_id=board_id, deadline=deadline_date)
    db.session.add(new_list)
    db.session.commit()
    socketio.emit("refresh_board", {"board_id": board_id}, room=f"board_{board_id}")
    flash("✅ List added successfully!")
    return redirect(url_for("view_board", board_id=board_id))

@app.route("/update_list/<int:list_id>", methods=["POST"])
@login_required
def update_list(list_id):
    list_item = List.query.get_or_404(list_id)
    list_item.name = request.form["list_name"].strip()
    deadline_str = request.form.get("deadline", "").strip()
    if deadline_str:
        try:
            list_item.deadline = datetime.strptime(deadline_str, "%Y-%m-%d").date()
        except ValueError:
            flash("⚠️ Invalid deadline format. Use YYYY-MM-DD.")
            return redirect(url_for("view_board", board_id=list_item.board_id))
    else:
        list_item.deadline = None
    db.session.commit()
    socketio.emit("refresh_board", {"board_id": list_item.board_id}, room=f"board_{list_item.board_id}")
    flash("✅ List updated successfully!")
    return redirect(url_for("view_board", board_id=list_item.board_id))

@app.route("/delete_list/<int:list_id>", methods=["POST"])
@login_required
def delete_list(list_id):
    list_item = List.query.get_or_404(list_id)
    board_id = list_item.board_id
    db.session.delete(list_item)
    db.session.commit()
    socketio.emit("refresh_board", {"board_id": board_id}, room=f"board_{board_id}")
    flash("🗑️ List deleted successfully!")
    return redirect(url_for("view_board", board_id=board_id))

# ------------------ CARD CRUD ------------------
@app.route("/add_card/<int:list_id>", methods=["POST"])
@login_required
def add_card(list_id):
    title = request.form["card_title"].strip()
    description = request.form.get("card_description", "").strip()
    deadline_str = request.form.get("card_deadline", "").strip()
    deadline_date = None
    if deadline_str:
        try:
            deadline_date = datetime.strptime(deadline_str, "%Y-%m-%d").date()
        except ValueError:
            flash("⚠️ Invalid date format for card deadline. Use YYYY-MM-DD.")
            return redirect(request.referrer or url_for("view_board", board_id=List.query.get(list_id).board_id))

    existing = Card.query.filter_by(list_id=list_id).order_by(Card.position).all()
    new_card = Card(title=title, description=description, list_id=list_id, position=len(existing), deadline=deadline_date)
    db.session.add(new_card)
    db.session.commit()
    socketio.emit("refresh_board", {"board_id": new_card.list.board_id}, room=f"board_{new_card.list.board_id}")
    flash("✅ Card added successfully!")
    return redirect(request.referrer)

@app.route("/update_card/<int:card_id>", methods=["POST"])
@login_required
def update_card(card_id):
    card = Card.query.get_or_404(card_id)
    card.title = request.form["card_title"].strip()
    card.description = request.form.get("card_description", "").strip()
    deadline_str = request.form.get("card_deadline", "").strip()
    if deadline_str:
        try:
            card.deadline = datetime.strptime(deadline_str, "%Y-%m-%d").date()
        except ValueError:
            flash("⚠️ Invalid date format for card deadline. Use YYYY-MM-DD.")
            return redirect(request.referrer or url_for("view_board", board_id=card.list_id))
    else:
        card.deadline = None
    db.session.commit()
    socketio.emit("refresh_board", {"board_id": card.list.board_id}, room=f"board_{card.list.board_id}")
    flash("✅ Card updated successfully!")
    return redirect(request.referrer)

@app.route("/delete_card/<int:card_id>", methods=["POST"])
@login_required
def delete_card(card_id):
    card = Card.query.get_or_404(card_id)
    board_id = card.list.board_id
    list_id = card.list_id
    db.session.delete(card)
    db.session.commit()
    # Reindex positions
    cards = Card.query.filter_by(list_id=list_id).order_by(Card.position).all()
    for i, c in enumerate(cards):
        c.position = i
    db.session.commit()
    socketio.emit("refresh_board", {"board_id": board_id}, room=f"board_{board_id}")
    flash("🗑️ Card deleted successfully!")
    return redirect(request.referrer)

# ------------------ MOVE CARD ------------------
@app.route("/move_card/<int:card_id>/<int:new_list_id>", methods=["POST"])
@login_required
def move_card(card_id, new_list_id):
    data = request.get_json() or {}
    ordered_ids = data.get("ordered_ids", [])
    card = Card.query.get_or_404(card_id)
    new_list = List.query.get_or_404(new_list_id)

    # Authorization: owner or collaborator
    if new_list.board.owner.id != current_user.id and current_user not in new_list.board.collaborators:
        return jsonify({"error": "Unauthorized"}), 403

    card.list_id = new_list_id
    db.session.commit()

    # Update card positions
    for index, cid in enumerate(ordered_ids):
        c = Card.query.get(int(cid))
        if c and c.list_id == new_list_id:
            c.position = index
    db.session.commit()

    # Broadcast to all collaborators in the room
    socketio.emit("refresh_board", {"board_id": new_list.board_id}, room=f"board_{new_list.board_id}")
    return jsonify({"message": "✅ Card moved and synced in real-time!"}), 200

# ------------------ SMART TASK SUGGESTIONS ------------------
@app.route("/suggest_tasks/<int:board_id>")
@login_required
def suggest_tasks(board_id):
    board = Board.query.get_or_404(board_id)
    name = board.name.lower() if board.name else ""
    if "web" in name:
        suggestions = ["Design homepage layout", "Build user login", "Connect database", "Test responsiveness", "Deploy website"]
    elif "app" in name:
        suggestions = ["Design app UI", "Implement authentication", "Add notifications", "Test API integration", "Prepare release build"]
    elif "study" in name or "project" in name:
        suggestions = ["Define objectives", "Collect data", "Analyze findings", "Prepare presentation", "Submit report"]
    else:
        suggestions = ["Plan tasks", "Assign roles", "Track progress", "Review work", "Wrap up project"]
    return jsonify({"board": board.name, "suggestions": suggestions})

@app.route("/add_suggested_task/<int:board_id>", methods=["POST"])
@login_required
def add_suggested_task(board_id):
    data = request.get_json() or {}
    title = (data.get("title") or "").strip()
    if not title:
        return jsonify({"error": "Empty title"}), 400
    first_list = List.query.filter_by(board_id=board_id).first()
    if not first_list:
        return jsonify({"error": "No lists on this board"}), 400
    new_card = Card(title=title, description="(Added from suggestion)", list_id=first_list.id, position=len(first_list.cards))
    db.session.add(new_card)
    db.session.commit()
    socketio.emit("refresh_board", {"board_id": board_id}, room=f"board_{board_id}")
    return jsonify({"message": f"✅ Task '{title}' added to {first_list.name}!"})

# ------------------ SOCKET.IO ------------------
@socketio.on("connect")
def on_connect():
    print("Socket connected:", request.sid)

@socketio.on("disconnect")
def on_disconnect():
    print("Socket disconnected:", request.sid)

@socketio.on("join_board")
def handle_join(data):
    room = f"board_{data['board_id']}"
    join_room(room)
    print(f"🟢 Joined {room}")

@socketio.on("leave_board")
def handle_leave(data):
    room = f"board_{data['board_id']}"
    leave_room(room)
    print(f"🔴 Left {room}")

# ------------------ RUN ------------------
if __name__ == "__main__":
    with app.app_context():
        db.create_all()
        print("✅ Database ready with real-time collaboration, drag-drop, deadlines & analytics.")
    socketio.run(app, debug=True, use_reloader=False, port=5002)
