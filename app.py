import os, sqlite3, uuid, json, tempfile, secrets, time
from datetime import datetime, timezone
from pathlib import Path
from functools import wraps
from dotenv import load_dotenv
from flask import Flask, request, session, redirect, url_for, render_template, flash, abort, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=True)

print("Google Client ID:", bool(os.getenv("GOOGLE_CLIENT_ID")))
print("Google Client Secret:", bool(os.getenv("GOOGLE_CLIENT_SECRET")))
print("Token Key:", bool(os.getenv("TOKEN_KEY")))
DATA=ROOT/'data'; DATA.mkdir(exist_ok=True)
MEDIA=DATA/'media'; MEDIA.mkdir(exist_ok=True)
app=Flask(__name__); app.secret_key=os.getenv('SECRET_KEY') or secrets.token_hex(32)
app.config.update(MAX_CONTENT_LENGTH=512*1024*1024, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=os.getenv('BASE_URL','').startswith('https://'))
BASE=os.getenv('BASE_URL','http://localhost:5000').rstrip('/')
SCOPES=['https://www.googleapis.com/auth/youtube.upload']
def db():
    c=sqlite3.connect(DATA/'app.db',timeout=30); c.row_factory=sqlite3.Row; return c
with db() as c:
    c.executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,password TEXT,token TEXT); CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY,user_id INTEGER,product TEXT,title TEXT,description TEXT,tags TEXT,visibility TEXT,images TEXT,video TEXT,thumbnail TEXT,scheduled TEXT,status TEXT DEFAULT 'draft',youtube_id TEXT,error TEXT);''')
def login_required(f):
    @wraps(f)
    def inner(*a,**k):
        if not session.get('uid'): return redirect(url_for('login'))
        return f(*a,**k)
    return inner
@app.before_request
def csrf():
    if 'csrf' not in session: session['csrf']=secrets.token_hex(32)
    if request.method=='POST' and not secrets.compare_digest(request.form.get('csrf',''),session['csrf']): abort(400)
def user():
    with db() as c: return c.execute('SELECT * FROM users WHERE id=?',(session['uid'],)).fetchone()
def post(pid):
    with db() as c: p=c.execute('SELECT * FROM posts WHERE id=? AND user_id=?',(pid,session['uid'])).fetchone()
    if not p: abort(404)
    return p
def r2():
    import boto3
    return boto3.client('s3',endpoint_url=f"https://{os.environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",aws_access_key_id=os.environ['R2_ACCESS_KEY_ID'],aws_secret_access_key=os.environ['R2_SECRET_ACCESS_KEY'],region_name='auto')
def save(f,allowed):
    if not f or not f.filename: return ''
    ext=Path(secure_filename(f.filename)).suffix.lower()
    if ext not in allowed: raise ValueError('Unsupported file extension')
    key=f'{session["uid"]}/{uuid.uuid4().hex}{ext}'
    if os.getenv('STORAGE')=='r2': r2().upload_fileobj(f.stream,os.environ['R2_BUCKET'],key,ExtraArgs={'ContentType':f.mimetype})
    else:
        path=MEDIA/key; path.parent.mkdir(exist_ok=True); f.save(path)
    return key
def remove(key):
    if not key: return
    if os.getenv('STORAGE')=='r2': r2().delete_object(Bucket=os.environ['R2_BUCKET'],Key=key)
    else: (MEDIA/key).unlink(missing_ok=True)
def cipher():
    from cryptography.fernet import Fernet
    return Fernet(os.environ['TOKEN_KEY'].encode())
@app.route('/register',methods=['GET','POST'])
@app.route('/login',methods=['GET','POST'])
def login():
    reg=request.path=='/register'
    if request.method=='POST':
        email=request.form['email'].strip().lower(); pw=request.form['password']
        with db() as c:
            if reg:
                if len(pw)<8: flash('Use at least 8 characters.'); return render_template('auth.html',reg=reg)
                try: c.execute('INSERT INTO users(email,password) VALUES(?,?)',(email,generate_password_hash(pw)))
                except sqlite3.IntegrityError: flash('Account already exists.'); return render_template('auth.html',reg=reg)
            u=c.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
            if u and check_password_hash(u['password'],pw):
                session.clear(); session['uid']=u['id']; return redirect(url_for('dashboard'))
        flash('Invalid credentials.')
    return render_template('auth.html',reg=reg)
@app.post('/logout')
def logout(): session.clear(); return redirect(url_for('login'))
@app.get('/')
@login_required
def dashboard():
    with db() as c: posts=c.execute('SELECT * FROM posts WHERE user_id=? ORDER BY id DESC',(session['uid'],)).fetchall()
    return render_template('dashboard.html',posts=posts,connected=bool(user()['token']),json=json)
@app.route('/post/new',methods=['GET','POST'])
@app.route('/post/<int:pid>/edit',methods=['GET','POST'])
@login_required
def edit(pid=None):
    p=post(pid) if pid else None
    if p and p['status'] in ('pending','successful'): abort(409)
    if request.method=='POST':
        f=request.form; action=f.get('action'); scheduled=None; status='draft'; created=[]
        try:
            if action=='schedule':
                if not user()['token']: raise ValueError('Connect YouTube before scheduling.')
                dt=datetime.fromisoformat(f.get('scheduled','')).replace(tzinfo=timezone.utc)
                if dt<=datetime.now(timezone.utc): raise ValueError('Schedule must be in the future (UTC).')
                scheduled=dt.isoformat(); status='scheduled'
            if f['visibility'] not in ('private','public','unlisted'): raise ValueError('Invalid visibility')
            if not f['title'].strip() or len(f['title'])>100: raise ValueError('Title must contain 1-100 characters.')
            images=json.loads(p['images']) if p else []
            for img in request.files.getlist('images'):
                key=save(img,{'.jpg','.jpeg','.png','.webp'});
                if key: images.append(key); created.append(key)
            video=save(request.files.get('video'),{'.mp4','.mov','.webm'}); thumb=save(request.files.get('thumbnail'),{'.jpg','.jpeg','.png'})
            created.extend(k for k in (video,thumb) if k)
            oldvideo=p['video'] if p else ''; oldthumb=p['thumbnail'] if p else ''
            if status=='scheduled' and not (video or oldvideo): raise ValueError('Upload a finished video first.')
            args=(f['product'],f['title'],f['description'],f['tags'],f['visibility'],json.dumps(images),video or oldvideo,thumb or oldthumb,scheduled,status)
            with db() as c:
                if p:
                    result=c.execute("UPDATE posts SET product=?,title=?,description=?,tags=?,visibility=?,images=?,video=?,thumbnail=?,scheduled=?,status=?,error=NULL WHERE id=? AND status NOT IN ('pending','successful')",args+(pid,))
                    if not result.rowcount: raise ValueError('Post is already being published.')
                else: c.execute('INSERT INTO posts(product,title,description,tags,visibility,images,video,thumbnail,scheduled,status,user_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',args+(session['uid'],))
            if video and oldvideo: remove(oldvideo)
            if thumb and oldthumb: remove(oldthumb)
            flash('Project saved.'); return redirect(url_for('dashboard'))
        except ValueError as e:
            for key in created: remove(key)
            flash(str(e))
    return render_template('edit.html',p=p,json=json)
@app.post('/post/<int:pid>/delete')
@login_required
def delete(pid):
    p=post(pid)
    with db() as c:
        result=c.execute("DELETE FROM posts WHERE id=? AND status!='pending'",(pid,))
        if not result.rowcount: abort(409)
    for key in json.loads(p['images'])+[p['video'],p['thumbnail']]: remove(key)
    return redirect(url_for('dashboard'))
@app.get('/media/<path:key>')
@login_required
def media(key):
    if not key.startswith(str(session['uid'])+'/') or '..' in key.split('/'): abort(404)
    if os.getenv('STORAGE')=='r2': return redirect(r2().generate_presigned_url('get_object',Params={'Bucket':os.environ['R2_BUCKET'],'Key':key},ExpiresIn=900))
    if not (MEDIA/key).is_file(): abort(404)
    return send_file(MEDIA/key,conditional=True)
def flow(state=None):
    from google_auth_oauthlib.flow import Flow
    return Flow.from_client_config({'web':{'client_id':os.environ['GOOGLE_CLIENT_ID'],'client_secret':os.environ['GOOGLE_CLIENT_SECRET'],'auth_uri':'https://accounts.google.com/o/oauth2/auth','token_uri':'https://oauth2.googleapis.com/token','redirect_uris':[BASE+'/oauth/callback']}},scopes=SCOPES,state=state,redirect_uri=BASE+'/oauth/callback')
@app.get('/connect')
@login_required
def connect():
    if not all(os.getenv(k) for k in ('GOOGLE_CLIENT_ID','GOOGLE_CLIENT_SECRET','TOKEN_KEY')): flash('Configure Google OAuth and TOKEN_KEY in .env first.'); return redirect(url_for('dashboard'))
    f=flow(); url,state=f.authorization_url(access_type='offline',prompt='consent'); session['oauth_state']=state; return redirect(url)
@app.get('/oauth/callback')
@login_required
def callback():
    state=session.pop('oauth_state',None)
    if not state or not secrets.compare_digest(state,request.args.get('state','')): abort(400)
    if request.args.get('error'): flash('YouTube authorization declined.'); return redirect(url_for('dashboard'))
    f=flow(state); f.fetch_token(code=request.args['code'])
    if not f.credentials.refresh_token: flash('No offline token granted. Reconnect YouTube.'); return redirect(url_for('dashboard'))
    with db() as c: c.execute('UPDATE users SET token=? WHERE id=?',(cipher().encrypt(f.credentials.to_json().encode()).decode(),session['uid']))
    flash('YouTube connected.'); return redirect(url_for('dashboard'))
@app.post('/disconnect')
@login_required
def disconnect():
    with db() as c:
        c.execute('UPDATE users SET token=NULL WHERE id=?',(session['uid'],)); c.execute("UPDATE posts SET status='draft',scheduled=NULL WHERE user_id=? AND status='scheduled'",(session['uid'],))
    return redirect(url_for('dashboard'))
if __name__ == '__main__':
    app.run(port=5001)
