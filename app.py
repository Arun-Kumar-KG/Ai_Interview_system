from flask import Flask, render_template, request, redirect
from flask import session
import mysql.connector
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import os
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
app = Flask(__name__)
def check_similarity(user_answer, correct_answer):

    text = [user_answer, correct_answer]

    vectorizer = TfidfVectorizer()

    vectors = vectorizer.fit_transform(text)

    similarity = cosine_similarity(
        vectors[0:1],
        vectors[1:2]
    )

    return similarity[0][0]
app.secret_key = "secretkey"

# Database connection
db = mysql.connector.connect(
    host="localhost",
    user="root",
    password="mysql",
    database="ai_interview_system"
)

cursor = db.cursor()

# Home page
@app.route('/')
def home():
    return redirect('/login')

# Register page
@app.route('/register', methods=['GET', 'POST'])
def register():

    if request.method == 'POST':
        name = request.form['name']
        email = request.form['email']
        password = request.form['password']

        sql = "INSERT INTO users (name, email, password) VALUES (%s, %s, %s)"
        values = (name, email, password)

        cursor.execute(sql, values)
        db.commit()

        return redirect('/login')

    return render_template('register.html')

# Login page
@app.route('/login', methods=['GET', 'POST'])
def login():

    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']

        sql = "SELECT * FROM users WHERE email=%s AND password=%s"
        values = (email, password)

        cursor.execute(sql, values)

        user = cursor.fetchone()

        if user:
            session['email'] = user[2]
            session['name'] = user[1]
            return redirect('/dashboard')
        else:
            return render_template('/wrong.html')

    return render_template('login.html')

@app.route('/dashboard')
def dashboard():
        if 'email' in session:
            return render_template('dashboard.html',name=session['name'])
        return redirect('/login')
@app.route('/interview/<category>',
          methods=['GET','POST'])
def interview(category):

    sql = "SELECT * FROM questions WHERE category=%s"
    values = (category,)

    cursor.execute(sql, values)

    questions = cursor.fetchall()

    return render_template('interview.html',
                           questions=questions,
                           category=category)
@app.route('/submit_answers', methods=['POST'])
def submit_answers():

    total = int(request.form['total_questions'])

    category = request.form['category']

    score = 0

    for i in range(1, total + 1):
        

        question_id = request.form[f'question{i}']

        user_answer = request.form[f'answer{i}'].lower()

        sql = "SELECT answer FROM questions WHERE id=%s"

        cursor.execute(sql, (question_id,))

        result = cursor.fetchone()
        

        if result:

            correct_answer = result[0].lower()

            similarity = check_similarity(
            user_answer,
            correct_answer
        )

        if similarity > 0.3:

            score += 1
        
    # Store result
    sql = """
    INSERT INTO results(user_email, category, score, total)
    VALUES(%s, %s, %s, %s)
    """

    values = (
        session['email'],
        category,
        score,
        total
    )

    cursor.execute(sql, values)

    db.commit()

    return render_template(
        'result.html',
        score=score,
        total=total
    )
@app.route('/history')
def history():

    sql = """
    SELECT category, score, total
    FROM results
    WHERE user_email=%s
    """

    cursor.execute(sql, (session['email'],))

    results = cursor.fetchall()

    return render_template(
        'history.html',
        results=results
    )

@app.route('/chart')
def chart():

    cursor.execute(
        "SELECT category, score FROM results WHERE user_email=%s",
        (session['email'],)
    )

    data = cursor.fetchall()

    categories = []
    scores = []

    for row in data:
        categories.append(row[0])
        scores.append(row[1])

    plt.figure(figsize=(6,4))
    plt.bar(categories, scores)
    plt.title("Interview Performance")
    plt.xlabel("Category")
    plt.ylabel("Score")

    chart_path = "static/chart.png"

    plt.savefig(chart_path)
    plt.close()

    return render_template(
        "chart.html",
        chart_image="chart.png"
    )
if __name__ == '__main__':
    app.run(debug=True)