import time, json, tempfile, os
from datetime import datetime, timezone
from pathlib import Path
from app import db, cipher, r2, MEDIA
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

def download(key,folder):
    path=Path(folder)/Path(key).name
    if os.getenv('STORAGE')=='r2': r2().download_file(os.environ['R2_BUCKET'],key,str(path))
    else: return str(MEDIA/key)
    return str(path)
def tick():
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        p=c.execute("SELECT * FROM posts WHERE status='scheduled' AND scheduled<=? ORDER BY scheduled LIMIT 1",(datetime.now(timezone.utc).isoformat(),)).fetchone()
        if not p: return False
        c.execute("UPDATE posts SET status='pending' WHERE id=?",(p['id'],))
    vid=None
    try:
        with db() as c: u=c.execute('SELECT * FROM users WHERE id=?',(p['user_id'],)).fetchone()
        creds=Credentials.from_authorized_user_info(json.loads(cipher().decrypt(u['token'].encode())))
        if not creds.valid: creds.refresh(Request())
        api=build('youtube','v3',credentials=creds,cache_discovery=False)
        with tempfile.TemporaryDirectory() as folder:
            path=download(p['video'],folder)
            req=api.videos().insert(part='snippet,status',body={'snippet':{'title':p['title'],'description':p['description'],'tags':[x.strip() for x in p['tags'].split(',') if x.strip()]},'status':{'privacyStatus':p['visibility']}},media_body=MediaFileUpload(path,chunksize=8*1024*1024,resumable=True))
            result=None
            while result is None: _,result=req.next_chunk(num_retries=3)
            vid=result['id']
            with db() as c: c.execute('UPDATE posts SET youtube_id=? WHERE id=?',(vid,p['id']))
            warning=None
            if p['thumbnail']:
                try: api.thumbnails().set(videoId=vid,media_body=MediaFileUpload(download(p['thumbnail'],folder))).execute()
                except Exception: warning='Video uploaded; thumbnail could not be applied.'
            with db() as c: c.execute("UPDATE posts SET status='successful',error=? WHERE id=?",(warning,p['id']))
    except Exception as e:
        with db() as c: c.execute('UPDATE posts SET status=?,error=? WHERE id=?',('successful' if vid else 'failed',f'{type(e).__name__}: check worker logs and YouTube account before retrying.',p['id']))
        print(type(e).__name__,flush=True)
    return True
if __name__=='__main__':
    print('Publishing worker running',flush=True)
    while True:
        try:
            if not tick(): time.sleep(10)
        except Exception as e: print(type(e).__name__,flush=True); time.sleep(10)
