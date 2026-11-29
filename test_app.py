import unittest, io, uuid
from app import app, db
class AppTest(unittest.TestCase):
    def test_draft_workflow(self):
        app.config['TESTING']=True
        client=app.test_client()
        client.get('/register')
        with client.session_transaction() as s: csrf=s['csrf']
        r=client.post('/register',data={'csrf':csrf,'email':uuid.uuid4().hex+'@example.com','password':'test-password'},follow_redirects=True)
        self.assertIn(b'Publishing dashboard',r.data)
        with client.session_transaction() as s: csrf=s['csrf']; uid=s['uid']
        r=client.post('/post/new',data={'csrf':csrf,'product':'Sample product','title':'Sample video','description':'Demo','tags':'demo','visibility':'private','action':'draft','video':(io.BytesIO(b'test data'),'sample.mp4')},follow_redirects=True)
        self.assertIn(b'Sample video',r.data)
        with db() as c: p=c.execute('SELECT * FROM posts WHERE user_id=?',(uid,)).fetchone()
        self.assertEqual(p['status'],'draft')
        self.assertEqual(client.get('/media/'+p['video']).status_code,200)
        client.post('/post/'+str(p['id'])+'/delete',data={'csrf':csrf})
        with db() as c: c.execute('DELETE FROM users WHERE id=?',(uid,))
if __name__=='__main__': unittest.main()
