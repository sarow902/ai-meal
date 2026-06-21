
from flask import Flask, render_template, request, redirect, url_for, session, jsonify, g
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timedelta
import sqlite3, os, secrets, json, re

DATABASE = os.path.join(os.path.dirname(__file__), "instance", "zaha_ai_meals.db")
SECRET_KEY = os.environ.get("ZAHA_SECRET_KEY", "change-this-secret-key")
ADMIN_PASSWORD = os.environ.get("ZAHA_ADMIN_PASSWORD", "admin123")
app = Flask(__name__)
app.secret_key = SECRET_KEY

NUTRITION_DB = {
    "chicken":{"name":"دجاج","cal":165,"p":31,"c":0,"f":3.6}, "rice":{"name":"أرز","cal":130,"p":2.7,"c":28,"f":.3},
    "egg":{"name":"بيض","cal":155,"p":13,"c":1.1,"f":11}, "tuna":{"name":"تونة","cal":132,"p":28,"c":0,"f":1},
    "oats":{"name":"شوفان","cal":389,"p":16.9,"c":66,"f":6.9}, "potato":{"name":"بطاطس","cal":77,"p":2,"c":17,"f":.1},
    "olive":{"name":"زيت زيتون","cal":884,"p":0,"c":0,"f":100}, "oil":{"name":"زيت","cal":884,"p":0,"c":0,"f":100},
    "tomato":{"name":"طماطم","cal":18,"p":.9,"c":3.9,"f":.2}, "cucumber":{"name":"خيار","cal":15,"p":.7,"c":3.6,"f":.1},
    "yogurt":{"name":"زبادي","cal":61,"p":3.5,"c":4.7,"f":3.3}, "lentils":{"name":"عدس","cal":116,"p":9,"c":20,"f":.4},
    "bread":{"name":"خبز","cal":265,"p":9,"c":49,"f":3.2}, "banana":{"name":"موز","cal":89,"p":1.1,"c":23,"f":.3}
}
ARABIC_MAP = {"دجاج":"chicken","فراخ":"chicken","ارز":"rice","أرز":"rice","رز":"rice","بيض":"egg","تونة":"tuna","شوفان":"oats","بطاطس":"potato","زيت زيتون":"olive","زيت":"oil","طماطم":"tomato","خيار":"cucumber","زبادي":"yogurt","عدس":"lentils","عيش":"bread","خبز":"bread","موز":"banana"}

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(error):
    con = g.pop("db", None)
    if con: con.close()

def init_db():
    os.makedirs(os.path.dirname(DATABASE), exist_ok=True)
    con = sqlite3.connect(DATABASE); cur = con.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS access_requests(
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, phone TEXT NOT NULL, requested_plan TEXT,
        status TEXT DEFAULT 'pending', created_at TEXT NOT NULL)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS clients(
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, phone TEXT UNIQUE NOT NULL, code TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL, plan TEXT NOT NULL, active INTEGER DEFAULT 1,
        device_fingerprint TEXT, device_bound_at TEXT, expires_at TEXT, created_at TEXT NOT NULL)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS meal_logs(
        id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT NOT NULL, ingredients TEXT NOT NULL,
        result_json TEXT NOT NULL, created_at TEXT NOT NULL)""")
    con.commit(); con.close()

@app.before_request
def setup(): init_db()

def admin_logged(): return session.get("admin") is True

def current_client():
    phone = session.get("phone")
    if not phone: return None
    client = db().execute("SELECT * FROM clients WHERE phone=? AND active=1", (phone,)).fetchone()
    if not client:
        session.clear(); return None
    if client["expires_at"] and datetime.fromisoformat(client["expires_at"]) < datetime.utcnow():
        session.clear(); return None
    return client

def find_food_key(line):
    lower = line.lower()
    for ar, key in ARABIC_MAP.items():
        if ar in line: return key
    for key in NUTRITION_DB:
        if key in lower: return key
    return None

def grams(line, key):
    lower=line.lower(); g=100
    m=re.search(r"(\d+(?:\.\d+)?)\s*(g|gm|gram|grams|جرام|جم)", lower)
    if m: g=float(m.group(1))
    tsp=re.search(r"(\d+(?:\.\d+)?)\s*(tsp|ملعقة صغيرة|معلقة صغيرة)", lower)
    if tsp: g=float(tsp.group(1))*(5 if key in ["oil","olive"] else 6)
    tbsp=re.search(r"(\d+(?:\.\d+)?)\s*(tbsp|ملعقة|معلقة)", lower)
    if tbsp: g=float(tbsp.group(1))*(14 if key in ["oil","olive"] else 15)
    if key=="egg" and not m:
        n=re.search(r"(\d+)", lower); g=(float(n.group(1)) if n else 1)*50
    return g

def calculate_meal(ingredients, goal):
    lines=[x.strip() for x in ingredients.replace("،",",").replace("\n",",").split(",") if x.strip()]
    items=[]; totals={"cal":0,"p":0,"c":0,"f":0}
    for line in lines:
        key=find_food_key(line)
        if not key: continue
        food=NUTRITION_DB[key]; gr=grams(line,key); factor=gr/100
        item={"name":food["name"],"grams":round(gr),"cal":round(food["cal"]*factor),"p":round(food["p"]*factor),"c":round(food["c"]*factor),"f":round(food["f"]*factor)}
        items.append(item)
        totals["cal"]+=food["cal"]*factor; totals["p"]+=food["p"]*factor; totals["c"]+=food["c"]*factor; totals["f"]+=food["f"]*factor
    if not items: return None
    advice=[]
    if totals["p"]<25: advice.append("زود مصدر بروتين مثل دجاج، تونة، بيض، زبادي أو عدس.")
    if goal in ["athlete","muscle_gain"] and totals["c"]<35: advice.append("للأداء أو زيادة العضلات، أضف كارب نظيف مثل الأرز أو البطاطس أو الشوفان.")
    if goal=="fat_loss" and totals["cal"]>750: advice.append("لخسارة الوزن، قلل الزيت أو كمية الكارب.")
    if not advice: advice.append("الوجبة متوازنة كبداية، ويمكن تعديل الكمية حسب هدفك اليومي.")
    return {"name":"Zaha Smart Meal","items":items,"totals":{k:round(v) for k,v in totals.items()},"steps":["حضّر المكونات بالكميات المكتوبة.","اطه البروتين بطريقة قليلة الدهون.","استخدم الخضار لزيادة الشبع والألياف.","اضبط الكمية حسب هدفك اليومي."],"advice":advice}

@app.route("/")
def index(): return render_template("index.html", client=current_client())

@app.route("/request-access", methods=["POST"])
def request_access():
    name=request.form.get("name","").strip(); phone=request.form.get("phone","").strip(); plan=request.form.get("plan","Zaha AI Plus").strip()
    if not phone: return render_template("index.html", request_msg="اكتب رقم الهاتف أولًا.", client=None)
    db().execute("INSERT INTO access_requests(name,phone,requested_plan,created_at) VALUES(?,?,?,?)",(name,phone,plan,datetime.utcnow().isoformat()))
    db().commit()
    return render_template("index.html", request_msg="تم إرسال طلبك. سيتم إصدار كود خاص بعد تأكيد الدفع.", client=None)

@app.route("/login", methods=["POST"])
def login():
    phone=request.form.get("phone","").strip(); code=request.form.get("code","").strip().upper(); password=request.form.get("password","").strip(); fingerprint=request.form.get("fingerprint","").strip()
    client=db().execute("SELECT * FROM clients WHERE phone=? AND code=? AND active=1",(phone,code)).fetchone()
    if not client or not check_password_hash(client["password_hash"], password):
        return render_template("index.html", error="بيانات الدخول غير صحيحة.", client=None)
    if client["expires_at"] and datetime.fromisoformat(client["expires_at"]) < datetime.utcnow():
        return render_template("index.html", error="انتهت صلاحية الاشتراك.", client=None)
    if not client["device_fingerprint"]:
        db().execute("UPDATE clients SET device_fingerprint=?, device_bound_at=? WHERE id=?",(fingerprint,datetime.utcnow().isoformat(),client["id"]))
        db().commit()
    elif client["device_fingerprint"] != fingerprint:
        return render_template("index.html", error="هذا الكود مرتبط بجهاز آخر ولا يمكن استخدامه هنا.", client=None)
    session["phone"]=phone
    return redirect(url_for("index"))

@app.route("/logout", methods=["POST"])
def logout():
    session.clear(); return redirect(url_for("index"))

@app.route("/api/generate", methods=["POST"])
def api_generate():
    client=current_client()
    if not client: return jsonify({"error":"unauthorized"}),401
    data=request.get_json(force=True)
    result=calculate_meal(data.get("ingredients",""), data.get("goal","balanced"))
    if not result: return jsonify({"error":"لم أتعرف على المكونات. اكتب مثلًا: 150g chicken, 100g rice, tomato."}),400
    db().execute("INSERT INTO meal_logs(phone,ingredients,result_json,created_at) VALUES(?,?,?,?)",(client["phone"],data.get("ingredients",""),json.dumps(result,ensure_ascii=False),datetime.utcnow().isoformat()))
    db().commit()
    return jsonify(result)

@app.route("/admin", methods=["GET","POST"])
def admin():
    if request.method=="POST":
        if request.form.get("admin_password","")==ADMIN_PASSWORD:
            session["admin"]=True; return redirect(url_for("admin"))
        return render_template("admin_login.html", error="كلمة مرور الأدمن غير صحيحة.")
    if not admin_logged(): return render_template("admin_login.html")
    requests=db().execute("SELECT * FROM access_requests ORDER BY id DESC").fetchall()
    clients=db().execute("SELECT * FROM clients ORDER BY id DESC").fetchall()
    return render_template("admin.html", requests=requests, clients=clients)

@app.route("/admin/create-client", methods=["POST"])
def admin_create_client():
    if not admin_logged(): return redirect(url_for("admin"))
    name=request.form.get("name","").strip() or "Zaha Client"; phone=request.form.get("phone","").strip()
    plan=request.form.get("plan","Zaha AI Plus"); days=int(request.form.get("days","30"))
    code=("ZAHA-"+secrets.token_hex(3)).upper(); password=secrets.token_urlsafe(6); expires_at=(datetime.utcnow()+timedelta(days=days)).isoformat()
    db().execute("INSERT OR REPLACE INTO clients(name,phone,code,password_hash,plan,active,expires_at,created_at) VALUES(?,?,?,?,?,?,?,?)",(name,phone,code,generate_password_hash(password),plan,1,expires_at,datetime.utcnow().isoformat()))
    db().execute("UPDATE access_requests SET status='approved' WHERE phone=?",(phone,))
    db().commit()
    return render_template("created.html", name=name, phone=phone, code=code, password=password, plan=plan, expires_at=expires_at)

@app.route("/admin/reset-device/<int:client_id>", methods=["POST"])
def reset_device(client_id):
    if not admin_logged(): return redirect(url_for("admin"))
    db().execute("UPDATE clients SET device_fingerprint=NULL, device_bound_at=NULL WHERE id=?",(client_id,))
    db().commit(); return redirect(url_for("admin"))

@app.route("/admin/deactivate/<int:client_id>", methods=["POST"])
def deactivate(client_id):
    if not admin_logged(): return redirect(url_for("admin"))
    db().execute("UPDATE clients SET active=0 WHERE id=?",(client_id,))
    db().commit(); return redirect(url_for("admin"))

if __name__=="__main__":
    init_db(); app.run(debug=True)
