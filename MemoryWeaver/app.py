from flask import Flask, render_template, request, redirect, url_for, flash, session
import mysql.connector
import spacy
import re
from datetime import datetime, time

nlp = spacy.load("en_core_web_sm")

app = Flask(__name__)
app.secret_key = "your_secret_key"

# ---------- MYSQL CONNECTION ----------
mydb = mysql.connector.connect(
    host="localhost",
    user="root",
    password="root",
    database="memory_weaver",
    charset="utf8"
)

def get_cursor():
    return mydb.cursor(buffered=True)

@app.route('/memory_query', methods=['GET', 'POST'])
def memory_query():
    if 'username' not in session:
        flash("Please login first!", "warning")
        return redirect(url_for('login_page'))

    answer = None
    if request.method == "POST":
        question = request.form['question'].lower()
        username = session['username']

        cursor = get_cursor()
        cursor.execute("""
            SELECT title, content, created_at 
            FROM journals 
            WHERE username=%s
        """, (username,))
        entries = cursor.fetchall()

        if not entries:
            answer = "No journal entries found."
        else:
            # Extract time if present
            extracted_time = extract_time_from_question(question)

            # Keyword/content match
            question_words = set(re.findall(r'\w+', question))
            best_entry = None
            best_score = -1

            for title, content, created_at in entries:
                score = 0

                # Keyword match
                content_words = set(re.findall(r'\w+', content.lower()))
                score += len(question_words & content_words)

                # Time match
                if extracted_time:
                    entry_time = created_at.time()
                    diff_seconds = abs(
                        (datetime.combine(datetime.today(), entry_time) -
                         datetime.combine(datetime.today(), extracted_time)).total_seconds()
                    )
                    # smaller diff → higher score
                    score += max(0, 10000 - diff_seconds) / 1000  # tweak weighting

                if score > best_score:
                    best_score = score
                    best_entry = (title, content, created_at)

            if best_entry:
                answer = f"📌 *{best_entry[0]}*\n{best_entry[1]}\n🕒 Recorded at: {best_entry[2]}"
            else:
                answer = "Sorry, no relevant memories found."

    return render_template("memory_query.html", answer=answer)

# ---------- LOGIN PAGE ----------
@app.route('/')
def login_page():
    return render_template("login.html")


# ---------- SIGNUP ----------
@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == "POST":
        username = request.form['username']
        email = request.form['email']
        password = request.form['password']

        cursor = get_cursor()
        sql = "INSERT INTO signin (username, email, password) VALUES (%s, %s, %s)"
        cursor.execute(sql, (username, email, password))
        mydb.commit()

        flash("Signup Successful! Please login.", "success")
        return redirect(url_for('login_page'))

    return render_template("signup.html")


# ---------- LOGIN ----------
@app.route('/login', methods=['POST'])
def login():
    email = request.form['email']
    password = request.form['password']

    cursor = get_cursor()
    sql = "SELECT * FROM signin WHERE email=%s AND password=%s"
    cursor.execute(sql, (email, password))
    user = cursor.fetchone()

    if user:
        session['username'] = user[1]
        session['email'] = user[2]
        return redirect(url_for('home'))
    else:
        flash("Invalid Email or Password!", "danger")
        return redirect(url_for('login_page'))


# ---------- HOME ----------
@app.route('/home')
def home():
    if 'username' not in session:
        return redirect(url_for('login_page'))
    return render_template("home.html", username=session['username'])


# ---------- NLP NAME EXTRACTION ----------
def extract_names(text):
    doc = nlp(text)
    names = []

    for ent in doc.ents:
        if ent.label_ == "PERSON":
            names.append(ent.text)

    return list(set(names))  # remove duplicates

def detect_relation(text, person_name):
    text = text.lower()
    name = person_name.lower()

    relations = {
        "mother": ["mother", "mom", "amma"],
        "father": ["father", "dad", "appa"],
        "friend": ["friend", "best friend", "close friend"],
        "sister": ["sister", "sis", "akka", "thangachi"],
        "brother": ["brother", "bro", "ann", "thambi"],
        "teacher": ["teacher", "sir", "madam", "professor"],
    }

    for rel, keywords in relations.items():
        for word in keywords:
            if word in text and name in text:
                return rel

    return ""   # default empty

def extract_description(text, person_name):
    sentences = text.split(".")
    related = []

    for s in sentences:
        if person_name.lower() in s.lower():
            related.append(s.strip())

    return ". ".join(related)

def save_names_to_people(username, names, content):
    cursor = get_cursor()

    for name in names:
        relation = detect_relation(content, name)
        description = extract_description(content, name)

        # check if already exists
        cursor.execute("SELECT id, relation, notes FROM people WHERE username=%s AND name=%s",
                       (username, name))
        existing = cursor.fetchone()

        if existing:
            # Merge description + relation
            existing_id = existing[0]
            old_relation = existing[1] or ""
            old_notes = existing[2] or ""

            # update relation if new found
            final_relation = relation if relation else old_relation

            # merge notes without duplicates
            new_notes = old_notes + " | " + description if description not in old_notes else old_notes

            cursor.execute("""
                UPDATE people SET relation=%s, notes=%s WHERE id=%s
            """, (final_relation, new_notes, existing_id))
        else:
            # Insert new person
            cursor.execute("""
                INSERT INTO people (username, name, relation, notes)
                VALUES (%s, %s, %s, %s)
            """, (username, name, relation, description))

        mydb.commit()

# ---------- JOURNAL ----------
@app.route('/journal')
def journal():
    if 'username' not in session:
        return redirect(url_for('login_page'))

    user = session['username']
    cursor = get_cursor()
    cursor.execute("SELECT id, title, created_at FROM journals WHERE username=%s ORDER BY created_at DESC", (user,))
    entries = cursor.fetchall()

    return render_template("journal.html", username=user, entries=entries)


@app.route('/save_journal', methods=['POST'])
def save_journal():
    if 'username' not in session:
        return redirect(url_for('login_page'))

    title = request.form['title']
    content = request.form['content']
    user = session['username']

    # Save journal entry
    cursor = get_cursor()
    sql = "INSERT INTO journals (username, title, content) VALUES (%s, %s, %s)"
    cursor.execute(sql, (user, title, content))
    mydb.commit()

    # ───────── NLP SECTION ─────────
    detected_names = extract_names(content)

    save_names_to_people(user, detected_names, content)

    # ───────────────────────────────

    flash("Journal entry saved successfully!", "success")
    return redirect(url_for('journal'))


@app.route('/view/<int:entry_id>')
def view_journal(entry_id):
    cursor = get_cursor()
    cursor.execute("SELECT title, content, created_at FROM journals WHERE id=%s", (entry_id,))
    data = cursor.fetchone()

    if not data:
        return "Entry not found", 404

    return render_template("view_journal.html", title=data[0], content=data[1], datetime=data[2])

# ---------- PEOPLE ----------
@app.route('/people')
def people():
    if 'username' not in session:
        return redirect(url_for('login_page'))

    user = session['username']
    cursor = get_cursor()
    cursor.execute("SELECT id, name FROM people WHERE username=%s", (user,))
    people_list = cursor.fetchall()

    return render_template("people.html", username=user, people_list=people_list)


@app.route('/add_person')
def add_person():
    if 'username' not in session:
        return redirect(url_for('login_page'))
    return render_template("add_person.html")


@app.route('/save_person', methods=['POST'])
def save_person():
    if 'username' not in session:
        return redirect(url_for('login_page'))

    name = request.form['name']
    relation = request.form['relation']
    notes = request.form['notes']
    user = session['username']

    cursor = get_cursor()
    sql = "INSERT INTO people (username, name, relation, notes) VALUES (%s, %s, %s, %s)"
    cursor.execute(sql, (user, name, relation, notes))
    mydb.commit()

    flash("Person added successfully!", "success")
    return redirect(url_for('people'))


@app.route('/person/<int:person_id>')
def view_person(person_id):
    cursor = get_cursor()
    cursor.execute("SELECT name, relation, notes, created_at FROM people WHERE id=%s", (person_id,))
    data = cursor.fetchone()

    if not data:
        return "Person not found", 404

    return render_template("view_person.html", name=data[0], relation=data[1], notes=data[2], datetime=data[3])


# ---------- CALENDAR ----------
@app.route('/calendar')
def calendar():
    if 'username' not in session:
        return redirect(url_for('login_page'))
    return render_template("calendar.html", username=session['username'])


@app.route('/get_memory')
def get_memory():
    if 'username' not in session:
        return {"error": "Unauthorized"}, 401

    user = session['username']
    selected_date = request.args.get("date")

    cursor = get_cursor()
    cursor.execute("SELECT title, content, created_at FROM journals WHERE username=%s AND DATE(created_at)=%s",
                   (user, selected_date))
    data = cursor.fetchall()

    if not data:
        return {"status": "empty"}

    memories = [{"title": r[0], "content": r[1], "datetime": str(r[2])} for r in data]
    return {"status": "ok", "memories": memories}


# ---------- PROFILE ----------
@app.route('/profile')
def profile():
    if 'email' not in session:
        return redirect(url_for('login_page'))

    email = session['email']
    username = session['username']

    cursor = get_cursor()
    cursor.execute("SELECT full_name, occupation, interests FROM user_profile WHERE email=%s", (email,))
    data = cursor.fetchone()

    user = {
        "username": username,
        "email": email,
        "full_name": data[0] if data else "",
        "occupation": data[1] if data else "",
        "interests": data[2] if data else ""
    }

    return render_template("profile.html", user=user)

@app.route('/update_profile', methods=['GET', 'POST'])
def update_profile():
    if 'email' not in session:
        return redirect(url_for('login_page'))

    email = session['email']
    cursor = get_cursor()

    if request.method == "POST":
        full_name = request.form['full_name']
        occupation = request.form['occupation']
        interests = request.form['interests']

        cursor.execute("SELECT email FROM user_profile WHERE email=%s", (email,))
        exists = cursor.fetchone()

        if exists:
            sql = """UPDATE user_profile 
                     SET full_name=%s, occupation=%s, interests=%s 
                     WHERE email=%s"""
            cursor.execute(sql, (full_name, occupation, interests, email))
        else:
            sql = """INSERT INTO user_profile (email, full_name, occupation, interests) 
                     VALUES (%s, %s, %s, %s)"""
            cursor.execute(sql, (email, full_name, occupation, interests))

        mydb.commit()
        flash("Profile Updated Successfully!", "success")
        return redirect(url_for('profile'))

    cursor.execute("SELECT full_name, occupation, interests FROM user_profile WHERE email=%s", (email,))
    data = cursor.fetchone()

    user = {
        "full_name": data[0] if data else "",
        "occupation": data[1] if data else "",
        "interests": data[2] if data else ""
    }

    return render_template("update_profile.html", user=user)


# ---------- LOGOUT ----------
@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login_page'))

# ---------- HELPER FUNCTION ----------
def extract_time_from_question(question):
    import re
    from datetime import time

    match = re.search(r'(\d{1,2})\s*(:\s*\d{2})?\s*(am|pm)?', question.lower())

    if not match:
        return None

    hour = int(match.group(1))
    minutes = match.group(2)
    period = match.group(3)

    if minutes:
        minutes = int(minutes.replace(":", ""))
    else:
        minutes = 0

    # Convert to 24-hour format
    if period == "pm" and hour != 12:
        hour += 12
    elif period == "am" and hour == 12:
        hour = 0

    return time(hour, minutes)

# ---------- ASK MEMORY ROUTE ----------
@app.route('/ask_memory', methods=['POST'])
def ask_memory():
    if 'username' not in session:
        return redirect(url_for('login_page'))

    question = request.form['question'].lower()
    username = session['username']

    extracted_time = extract_time_from_question(question)

    cursor = get_cursor()
    cursor.execute("""
        SELECT title, content, created_at 
        FROM journals 
        WHERE username=?
        ORDER BY created_at
    """, (username,))
    entries = cursor.fetchall()

    if not entries:
        return render_template("memory_query.html", answer="No journal entries found.")

    # Find closest entry by time
    closest_entry = None
    smallest_diff = None

    for title, content, created_at in entries:
        entry_time = created_at.time()

        if extracted_time:
            difference = abs(
                (datetime.combine(datetime.today(), entry_time) -
                 datetime.combine(datetime.today(), extracted_time)).total_seconds()
            )
            if smallest_diff is None or difference < smallest_diff:
                smallest_diff = difference
                closest_entry = (title, content, created_at)
        else:
            # If no time specified, just pick the first entry
            closest_entry = (title, content, created_at)
            break

    if not closest_entry:
        return render_template("memory_query.html", answer="No matching memory found.")

    # ---------- Extract relevant description ----------
    # Split content into sentences and keep only ones containing question keywords
    question_words = set(re.findall(r'\w+', question))
    sentences = re.split(r'(?<=[.!?]) +', closest_entry[1])
    relevant_sentences = []

    for s in sentences:
        words = set(re.findall(r'\w+', s.lower()))
        if question_words & words:
            relevant_sentences.append(s.strip())

    # If no sentence matches, fallback to full content
    description = " ".join(relevant_sentences) if relevant_sentences else closest_entry[1]

    # ---------- RESPONSE ----------
    response = f"Closest memory near that time:\n\n" \
               f"📌 *{closest_entry[0]}*\n" \
               f"{description}\n\n" \
               f"🕒 Recorded at: {closest_entry[2]}"

    return render_template("memory_query.html", answer=response)


# ---------- MAIN ----------
if __name__ == '__main__':
    app.run(debug=True, port=5001)

