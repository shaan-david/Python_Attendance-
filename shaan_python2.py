import gradio as gr
import mysql.connector
import pandas as pd
from datetime import datetime
import calendar
import smtplib
import os
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

EMAIL_USER = os.getenv("EMAIL_USER")
EMAIL_PASS = os.getenv("EMAIL_PASS")

conn = mysql.connector.connect(
    host="localhost",
    user="root",
    password="mysql",
    database="college_attendance2"
)

cursor = conn.cursor()

# ---------------- MONTH GENERATOR ----------------

def generate_month(year,month):

    today=datetime.today()

    cursor.execute("SELECT holiday_date FROM holidays")
    holidays=[str(x[0]) for x in cursor.fetchall()]

    num_days=calendar.monthrange(int(year),int(month))[1]

    dates=[]

    for day in range(1,num_days+1):

        d=datetime(int(year),int(month),day)
        date_str=d.strftime("%Y-%m-%d")

        if d>today:
            break

        if d.weekday()==6 or date_str in holidays:
            dates.append((date_str,"H"))
        else:
            dates.append((date_str,"W"))

    return dates

# ---------------- LOAD ATTENDANCE ----------------

def load_matrix(year,month):

    dates=generate_month(year,month)

    cursor.execute("SELECT id,name FROM students")
    students=cursor.fetchall()

    rows=[]

    for sid,name in students:

        row=[name]
        total=0
        present=0

        for date_str,dtype in dates:

            if dtype=="H":
                row.append("H")
                continue

            cursor.execute(
                "SELECT status FROM attendance WHERE student_id=%s AND date=%s",
                (sid,date_str)
            )

            r=cursor.fetchone()
            val=float(r[0]) if r else 1

            row.append(val)

            total+=1
            present+=val

        percent=(present/total*100) if total else 0

        row.append(name)
        row.append(round(percent,1))

        rows.append(row)

    columns=["Student"]+[d[0] for d in dates]+["Student Name","Attendance %"]

    return pd.DataFrame(rows,columns=columns)

# ---------------- SAVE ATTENDANCE ----------------

def save_matrix(df,year,month):

    dates=generate_month(year,month)

    cursor.execute("SELECT id,name FROM students")
    students=cursor.fetchall()

    student_map={name:sid for sid,name in students}

    for _,row in df.iterrows():

        sid=student_map[row["Student"]]

        for date_str,dtype in dates:

            if dtype=="H":
                continue

            value=float(row[date_str])

            cursor.execute("""
            INSERT INTO attendance (student_id,date,status)
            VALUES (%s,%s,%s)
            ON DUPLICATE KEY UPDATE status=%s
            """,(sid,date_str,value,value))

    conn.commit()

    return load_matrix(year,month)

# ---------------- NEW FEATURE ----------------

def mark_all_present(year, month, date):

    cursor.execute("SELECT id FROM students")
    students = cursor.fetchall()

    for (sid,) in students:

        cursor.execute("""
        INSERT INTO attendance (student_id,date,status)
        VALUES (%s,%s,%s)
        ON DUPLICATE KEY UPDATE status=%s
        """,(sid,date,1,1))

    conn.commit()

    return load_matrix(year,month)

# ---------------- ABSENTEES ----------------

def get_absentees(date):

    cursor.execute("SELECT id,name FROM students")
    students=cursor.fetchall()

    absentees=[]

    for sid,name in students:

        cursor.execute(
            "SELECT status FROM attendance WHERE student_id=%s AND date=%s",
            (sid,date)
        )

        r=cursor.fetchone()

        if not r or float(r[0])==0:
            absentees.append(name)

    return "\n".join(absentees) if absentees else "No absentees"

def get_month_dates(year,month):
    dates=generate_month(year,month)
    return gr.update(choices=[d[0] for d in dates])

# ---------------- STUDENTS ----------------

def add_student(name,email):
    cursor.execute(
        "INSERT INTO students (name,email) VALUES (%s,%s)",
        (name,email)
    )
    conn.commit()
    return "Student Added"

def get_students():
    cursor.execute("SELECT id,name,email FROM students")
    data=cursor.fetchall()
    return pd.DataFrame(data,columns=["ID","Name","Email"])

def update_students(df):
    for _,row in df.iterrows():
        cursor.execute(
            "UPDATE students SET name=%s,email=%s WHERE id=%s",
            (row["Name"],row["Email"],row["ID"])
        )
    conn.commit()
    return "Students Updated"

def delete_student(student_id):
    cursor.execute("DELETE FROM attendance WHERE student_id=%s",(student_id,))
    cursor.execute("DELETE FROM students WHERE id=%s",(student_id,))
    conn.commit()
    return "Student Deleted"

# ---------------- HOLIDAY ----------------

def add_holiday(date,reason):
    cursor.execute(
        "INSERT INTO holidays (holiday_date,reason) VALUES (%s,%s)",
        (date,reason)
    )
    conn.commit()
    return "Holiday Added"

def remove_holiday(date):
    cursor.execute(
        "DELETE FROM holidays WHERE holiday_date=%s",
        (date,)
    )
    conn.commit()
    return "Holiday Removed"

# ---------------- STUDENT REPORT ----------------

def get_student_attendance_report(student_name,year,month):

    cursor.execute("SELECT id FROM students WHERE name=%s",(student_name,))
    data=cursor.fetchone()

    if not data:
        return pd.DataFrame(),"Student not found"

    sid=data[0]
    dates=generate_month(year,month)

    rows=[]
    total=0
    present=0

    for date_str,dtype in dates:

        if dtype=="H":
            rows.append([date_str,"Holiday"])
            continue

        cursor.execute(
            "SELECT status FROM attendance WHERE student_id=%s AND date=%s",
            (sid,date_str)
        )

        r=cursor.fetchone()

        if r and float(r[0])==1:
            status="Present"
            present+=1
        else:
            status="Absent"

        total+=1
        rows.append([date_str,status])

    percent=round((present/total)*100,2) if total else 0
    df=pd.DataFrame(rows,columns=["Date","Status"])

    return df,f"{percent}%"

# ---------------- EMAIL PREVIEW ----------------

def preview_bulk_email(period,year,month,student):

    if student=="All Students":
        cursor.execute("SELECT id,name,email FROM students")
    else:
        cursor.execute("SELECT id,name,email FROM students WHERE name=%s",(student,))

    students=cursor.fetchall()

    rows=[]
    subject=f"REVA Attendance Report ({period})"
    body=""

    logo_url="https://drive.google.com/uc?export=view&id=19NWaTHISW6u-UucmBQK-6XdCJYxHzSiP"

    for sid,name,email in students:

        dates = generate_month(year,month)

        total = 0
        present = 0

        for date_str, dtype in dates:

            if dtype == "H":
                continue

            cursor.execute(
                "SELECT status FROM attendance WHERE student_id=%s AND date=%s",
                (sid, date_str)
            )

            r = cursor.fetchone()
            val = float(r[0]) if r else 1

            total += 1
            present += val

        percent = round((present / total) * 100, 2) if total else 0

        if percent >= 90:
            color="green"
            message="🎉 Excellent attendance! Keep up the great work."
        elif percent >= 75:
            color="orange"
            message="Good attendance. Please try to maintain above 90%."
        else:
            color="red"
            message="Attendance is low. Please improve."

        rows.append([name,email,percent])

        body+=f"""
        <div style="border:1px solid #ddd;padding:20px;border-radius:10px;margin-bottom:20px">
        <div style="text-align:center">
        <img src="{logo_url}" width="160"><br>
        <h2>RACE REVA Attendance System</h2>
        </div>
        <p>Hello <b>{name}</b>,</p>
        <p>Your <b>{period}</b> attendance report is shown below.</p>
        <h3 style="color:{color}">Attendance : {percent} %</h3>
        <p>{message}</p>
        <hr>
        <p style="font-size:12px;color:gray">
        This is an automated email generated by the system.
        </p>
        </div>
        """

    df=pd.DataFrame(rows,columns=["Student","Email","Attendance %"])

    return df,subject,body

# ---------------- SEND EMAIL ----------------

def send_bulk_email(period,year,month,student,subject,body):

    server=smtplib.SMTP("smtp.gmail.com",587)
    server.starttls()
    server.login(EMAIL_USER,EMAIL_PASS)

    if student=="All Students":
        cursor.execute("SELECT id,name,email FROM students")
    else:
        cursor.execute("SELECT id,name,email FROM students WHERE name=%s",(student,))

    students=cursor.fetchall()

    for sid,name,email in students:

        msg=MIMEMultipart()
        msg["From"]=EMAIL_USER
        msg["To"]=email
        msg["Subject"]=subject

        msg.attach(MIMEText(body,"html"))
        server.send_message(msg)

    server.quit()
    return "Emails Sent Successfully"

# ---------------- ROW SELECT ----------------

def select_student_row(df, student_name):
    if student_name in df["Student"].values:
        return df[df["Student"] == student_name]
    return df

def load_all(year,month):
    df = load_matrix(year,month)
    students = df["Student"].tolist()
    return df, gr.update(choices=students)

# ---------------- DROPDOWNS ----------------

def load_dropdowns():
    cursor.execute("SELECT name FROM students")
    names=[x[0] for x in cursor.fetchall()]
    return (
        gr.update(choices=names),
        gr.update(choices=["All Students"]+names)
    )

# ---------------- UI ----------------

with gr.Blocks() as app:

    gr.Markdown("# 🎓 RACE REVA Attendance System")

    with gr.Row():
        year_input=gr.Textbox(label="Year",value=str(datetime.today().year))
        month_input=gr.Textbox(label="Month",value=str(datetime.today().month))
        load_btn=gr.Button("Load Month")

    with gr.Tab("📅 Attendance"):
        table=gr.Dataframe(interactive=True)
        selected_student = gr.Dropdown(label="Select Student", choices=[])
        view_btn = gr.Button("View Student")

        present_date = gr.Textbox(label="Date (YYYY-MM-DD)")
        mark_present_btn = gr.Button("Mark All Present")

        save_btn=gr.Button("Save Attendance")

    with gr.Tab("🚫 Absentees"):
        absent_date=gr.Dropdown(label="Select Date",choices=[])
        absent_btn=gr.Button("Get Absentees")
        absentee_box=gr.Textbox(lines=10)

    with gr.Tab("👨‍🎓 Students"):
        student_table=gr.Dataframe(headers=["ID","Name","Email"],interactive=True)
        load_students_btn=gr.Button("Load Students")
        update_students_btn=gr.Button("Update Students")
        delete_id=gr.Textbox(label="Student ID")
        delete_btn=gr.Button("Delete Student")
        student_status=gr.Textbox()

    with gr.Tab("➕ Add Student"):
        new_student=gr.Textbox(label="Name")
        new_email=gr.Textbox(label="Email")
        add_btn=gr.Button("Add Student")
        status_box=gr.Textbox()

    with gr.Tab("📅 Holidays"):
        holiday_date=gr.Textbox(label="Holiday Date")
        holiday_reason=gr.Textbox(label="Reason")
        holiday_btn=gr.Button("Add Holiday")
        remove_holiday_btn=gr.Button("Remove Holiday")
        holiday_status=gr.Textbox()

    with gr.Tab("📊 Student Attendance Report"):
        report_student=gr.Dropdown(label="Select Student",choices=[])
        report_table=gr.Dataframe()
        percent_box=gr.Textbox(label="Attendance Percentage")
        report_btn=gr.Button("Load Attendance Report")

    with gr.Tab("📧 Bulk Email"):
        email_period=gr.Dropdown(
            choices=["Monthly","Week 1","Week 2","Week 3","Week 4"],
            label="Select Period"
        )
        email_student=gr.Dropdown(label="Select Student",choices=[])
        preview_table=gr.Dataframe()
        email_subject=gr.Textbox(label="Email Subject")
        email_body=gr.Textbox(label="Email Body",lines=12)
        preview_btn=gr.Button("Preview Email")
        send_bulk_btn=gr.Button("Send Emails")
        bulk_status=gr.Textbox()

    load_btn.click(load_all,[year_input,month_input],[table,selected_student])
    save_btn.click(save_matrix,[table,year_input,month_input],table)
    view_btn.click(select_student_row,[table,selected_student],table)

    mark_present_btn.click(mark_all_present,[year_input,month_input,present_date],table)

    load_btn.click(get_month_dates,[year_input,month_input],absent_date)
    absent_btn.click(get_absentees,absent_date,absentee_box)

    add_btn.click(add_student,[new_student,new_email],status_box)

    load_students_btn.click(get_students,outputs=student_table)
    update_students_btn.click(update_students,student_table,student_status)
    delete_btn.click(delete_student,delete_id,student_status)

    holiday_btn.click(add_holiday,[holiday_date,holiday_reason],holiday_status)
    remove_holiday_btn.click(remove_holiday,holiday_date,holiday_status)

    report_btn.click(
        get_student_attendance_report,
        [report_student,year_input,month_input],
        [report_table,percent_box]
    )

    preview_btn.click(
        preview_bulk_email,
        [email_period,year_input,month_input,email_student],
        [preview_table,email_subject,email_body]
    )

    send_bulk_btn.click(
        send_bulk_email,
        [email_period,year_input,month_input,email_student,email_subject,email_body],
        bulk_status
    )

    app.load(
        load_dropdowns,
        outputs=[report_student,email_student]
    )

app.launch()
