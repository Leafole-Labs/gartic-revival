import asyncio
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from aiohttp import CookieJar
from aiohttp.test_utils import TestServer
from PIL import Image

from revival.app import create_app
from revival.config import Settings
from revival.services import SERVICES


try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin

class Features(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = Settings(self.root / "test.db")
        self.app = create_app(self.settings)
        self.service = self.app[SERVICES]
        self.server = TestServer(self.app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        await bootstrap_admin(self.server, self.settings)
        self.clients = []

    async def client(self):
        from aiohttp import ClientSession
        client = ClientSession(base_url=self.server.make_url('/'),cookie_jar=CookieJar(unsafe=True))
        self.addAsyncCleanup(client.close)
        self.clients.append(client)
        r = await client.get('/api/v1/session')
        client.headers.update({"Origin":self.settings.origin,"X-CSRF":(await r.json())['csrf']})
        return client

    async def api(self,client,path,data=None,method=None,status=200):
        kwargs = {"data":data} if isinstance(data,bytes) else {"json":data}
        r = await client.request(method or ('POST' if data is not None else 'GET'),'/api/v1/'+path,**kwargs)
        value = await r.json() if r.status!=204 else {}
        self.assertEqual(r.status,status,(path,value))
        if 'csrf' in value:
            client.headers['X-CSRF']=value['csrf']
        return value

    def token(self):
        return next((self.root/'mailbox').glob('*.txt')).read_text().strip().split('=')[-1]

    async def account(self,login):
        client = await self.client()
        address = login+'@example.org'
        fields = dict(nick=login,email=address,confirmEmail=address,name=login,password='password-test',
                      confirmPassword='password-test',accepted=True)
        await self.api(client,'users',fields)
        await self.api(client,'sessions',fields)
        return client

    async def test_registration_is_active_without_email_confirmation(self):
        a = await self.client()
        address = 'direto@example.org'
        fields = dict(nick='Direto', email=address, confirmEmail=address, name='Direto',
                      password='password-test', confirmPassword='password-test', accepted=True)
        created = await self.api(a, 'users', fields)
        self.assertEqual(created, {'active': True})
        mailbox = self.root / 'mailbox'
        self.assertEqual(list(mailbox.glob('*.txt')) if mailbox.exists() else [], [])
        await self.api(a, 'sessions', dict(nick='Direto', password='password-test'))
        self.assertEqual((await self.api(a, 'me'))['status'], 'active')
        # Conta legada pendente é ativada automaticamente no primeiro login.
        b = await self.client()
        address = 'legado@example.org'
        fields = dict(nick='Legado', email=address, confirmEmail=address, name='Legado',
                      password='password-test', confirmPassword='password-test', accepted=True)
        await self.api(b, 'users', fields)
        await self.service.db.write(lambda db: db.execute(
            "UPDATE users SET status='pending',verifiedAt=NULL WHERE name='Legado'").rowcount)
        await self.api(b, 'sessions', dict(nick='Legado', password='password-test'))
        self.assertEqual((await self.api(b, 'me'))['status'], 'active')
        self.assertEqual(await self.service.db.query(
            "SELECT status,verifiedAt IS NOT NULL FROM users WHERE name='Legado'"), [('active', 1)])

    async def test_account(self):
        a = await self.account("Teste")
        self.assertFalse((await self.api(a,'availability?nick=teste'))['available'])
        await self.api(a,'me',dict(name='Novo',current='password-test'),'PATCH')
        self.assertEqual((await self.api(a,'users/teste'))['name'],'Novo')
        b = await self.client()
        public = await self.api(b,"users/teste")
        self.assertFalse({"name","email","passwordHash"} & public.keys())
        await self.api(b,'sessions',dict(nick='Teste',password='invalid'),status=401)
        await self.api(b,'resets',dict(email='Teste@example.org'))
        payload=dict(password='nova-senha-123',confirmPassword='nova-senha-123',token=self.token())
        await self.api(b,'resets/confirm',payload)
        await self.api(b,'resets/confirm',payload,status=400)
        await self.api(a,'me',status=401)
        await self.api(b,'sessions',dict(nick='Teste',password='nova-senha-123'))
        self.assertNotIn('email',await self.api(b,'users/teste'))

    async def test_mural(self):
        a,b = await self.account("Teste"),await self.account("Outro")
        await self.api(a,"me/avatar",b"invalid",status=400)
        f=io.BytesIO()
        Image.new("RGB",(500,500)).save(f,"JPEG")
        await self.api(a,"me/avatar",f.getvalue())
        photo = await b.get('/api/v1/users/teste/avatar')
        self.assertEqual(Image.open(io.BytesIO(await photo.read())).size,(256,256))
        await self.api(a,'drawings',dict(operations=[[1,2,[[900,1]]]]),status=400)
        ops = [[2,4,[[0,1],[13,13]]]]
        drawing = await self.api(a,'drawings',dict(operations=ops))
        data = dict(drawing=drawing['id'],title="Pão")
        await self.api(b,'posts',data,status=403)
        post = await self.api(a,'posts',data)
        self.assertEqual((await self.api(b,'posts?q=pao'))['rows'][0]['title'],'Pão')
        await self.api(b,'cases',dict(kind='report',target='post',id=post['id'],body='Teste'))
        await self.api(b,'cases',status=403)
        await self.service.db.write(lambda db:db.execute("UPDATE users SET role='moderator' WHERE name='Outro'").rowcount)
        await self.api(b,'cases/1/resolve',dict(action='hide',reason='teste'))
        self.assertFalse((await self.api(b,'posts'))['rows'])
        self.assertEqual(await self.service.db.query('SELECT action FROM case_actions'),[('hide',)])
        await self.api(a,'cases',dict(kind='contact',body='Olá',email='a@test.org',name='Test'))
        await self.api(a,'cases',dict(kind='suggest',category=1,body='Adjetivo',term='magenta'))
        self.assertEqual(len((await self.api(b,'cases'))['rows']),2)

    async def test_duplicates_throttle_and_token_expiry(self):
        a = await self.account("Teste")
        b = await self.client()
        fields = dict(nick='TESTE',email='outro@example.org',confirmEmail='outro@example.org',name='Outro',
                      password='password-test',confirmPassword='password-test',accepted=True)
        await self.api(b,'users',fields,status=409)
        fields.update(nick='Outro',email='teste@example.org',confirmEmail='teste@example.org')
        await self.api(b,'users',fields,status=409)
        await self.api(b,'resets',dict(email='teste@example.org'))
        raw=self.token()
        from unittest.mock import patch
        with patch("revival.accounts.now",return_value=9_000_000_000_000):
            await self.api(b,'resets/confirm',dict(token=raw,password='pass-testing',confirmPassword='pass-testing'),status=400)
        for i in range(6):
            await self.api(b,'sessions',dict(nick='Teste',password='wrong'),status=401 if i<5 else 429)
        self.assertEqual((await self.api(a,'me'))['nick'],'Teste')

    async def test_guest_timeout_and_spectator(self):
        a,b,spectator = [await self.client() for _ in range(3)]
        code = (await self.api(a,'rooms?category=1'))['rooms'][0]['publicKey']
        path='rooms/'+code+'/join'
        await self.api(a,path,dict(nick='guest1'))
        await self.api(b,path,dict(nick='guest2'))
        m = self.service.games[code]
        stamp = [100.]
        m.clock=lambda:stamp[0]
        x,y = await self.connect(a,code),await self.connect(b,code)
        for ws in (x,y):
            await self.receive(ws,'ready')
            await ws.send_json(dict(type='ready',v=1,seq=1))
        while (await self.receive(x,'state'))['phase']!='countdown':
            pass
        stamp[0]+=6
        while (await self.receive(x,'state'))['phase']!='drawing':
            pass
        await self.api(spectator,path,dict(nick='Guest3'))
        z=await self.connect(spectator,code)
        state=await self.receive(z,'state')
        self.assertIsNone(state['word'])
        await z.send_json(dict(type='guess',round=m.round,seq=1,v=1,text=m.word[1]))
        await self.receive(z,'error')
        await x.send_json(dict(type='chat',seq=2,v=1,text=m.word[1]))
        await self.receive(x,'error')
        await y.close()
        for _ in range(100):
            if len(m.connected())==1:
                break
            await asyncio.sleep(.01)
        stamp[0]+=31
        async with m.lock:
            await m.advance()
        self.assertEqual(m.phase,'waiting')
        self.assertEqual(await self.service.db.query("SELECT state FROM games"),[('interrupted',)])
        self.assertEqual((await self.api(a,'ranking'))['rows'],[])

    async def test_withdraw_and_pagination(self):
        a=await self.account('Autor')
        b=await self.client()
        drawing=await self.api(a,'drawings',dict(operations=[[0,4,[[0,0]]]]))
        post=await self.api(a,'posts',dict(drawing=drawing['id'],title='Teste'))
        self.assertEqual((await self.api(b,'posts?page=2'))['rows'],[])
        await self.api(b,'posts/'+str(post['id']),{},'DELETE',403)
        await self.api(a,'posts/'+str(post['id']),{},'DELETE')
        await self.api(b,'drawings/'+str(drawing['id']),status=404)
        self.assertFalse((await self.api(a,'posts'))['rows'])

    async def test_restart_real_portal_and_moderator(self):
        from revival.__main__ import promote
        a=await self.account('Operador')
        item=await self.api(a,'drawings',dict(operations=[[2,4,[[10,10]]]]))
        await self.api(a,'posts',dict(drawing=item['id'],title='Persistente'))
        await self.api(a,'cases',dict(kind='contact',name='Ana',email='ana@example.org',body='Ajuda'))
        await self.server.close()
        await promote(self.settings,'Operador')
        self.app=create_app(self.settings)
        self.server=TestServer(self.app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        b=await self.client()
        await self.api(b,'sessions',dict(nick='Operador',password='password-test'))
        self.assertEqual((await self.api(b,'me'))['role'],'moderator')
        self.assertEqual((await self.api(b,'cases'))['rows'][0]['body'],'Ajuda')
        self.assertEqual((await self.api(b,'posts'))['rows'][0]['title'],'Persistente')

    async def test_rooms(self):
        owner,other = await self.account("Dono"), await self.account("Outro")
        cfg = dict(name="Minha sala",visibility="private",password="segredo1",categories=[1],target=50,
                   drawSec=30,intervalSec=5,difficulty=0,capacity=2,toolkit="full")
        code = (await self.api(owner,"rooms",cfg))['publicKey']
        path = 'rooms/'+code
        self.assertNotIn(code,str(await self.api(other,"rooms")))
        cfg.update(revision=1,name='Nova sala')
        await self.api(other,path,cfg,'PATCH',403)
        await self.api(owner,path,cfg,'PATCH')
        await self.api(other,path+'/join',dict(password='bad'),status=403)
        await self.api(owner,path+'/join',cfg)
        third = await self.client()
        async def enter(client):
            r = await client.post('/api/v1/'+path+'/join',json=dict(nick='Third',password='segredo1'))
            await r.read()
            return r.status
        self.assertEqual(sorted(await asyncio.gather(enter(other),enter(third))),[200,409])
        await self.api(owner,path+'/leave',{})
        self.assertEqual((await self.api(owner,path))['occupied'],1)
        await self.api(owner,path,{},'DELETE')
        await self.api(other,path,status=404)

    async def test_private_room_belongs_to_admitted_session(self):
        owner = await self.account('Titular')
        other = await self.client()
        await self.api(other, 'sessions', dict(nick='Titular',password='password-test'))
        config = dict(name='Fechada',visibility='private',password='senha-sala',categories=[2],
                      target=50,drawSec=30,intervalSec=5,difficulty=2,capacity=2,toolkit='basic')
        code = (await self.api(owner,'rooms',config))['publicKey']
        path = 'rooms/'+code
        await self.api(owner,path+'/join',config)
        ws = await self.connect(owner,code)
        await self.receive(ws,'ready')
        room = await self.api(other,path)
        self.assertFalse(room['joined'])
        self.assertNotIn('passwordHash',room)
        await self.api(other,path+'/join',dict(password='errada'),status=403)
        await self.api(other,path+'/join',config,status=409)
        await self.api(other,path+'/leave',{},status=403)
        refused = await self.connect(other,code)
        self.assertEqual((await refused.receive(timeout=3)).data,1008)
        self.assertEqual((await self.api(owner,'rooms'))['current'],code)
        closing = asyncio.create_task(ws.receive(timeout=4))
        await self.api(owner,'session',{},'DELETE',204)
        self.assertEqual((await closing).data,1008)
        self.assertEqual((await self.api(other,path))['occupied'],0)
        await self.api(other,path+'/join',config)
        self.assertTrue((await self.api(other,path))['joined'])

    async def test_public_read_and_write_permissions(self):
        a = await self.account('Confirmado')
        guest = await self.client()
        for path in ('drawings','cases'):
            await self.api(guest,path,status=403)
        for path in ('drawings','posts','rooms','me/avatar'):
            await self.api(guest,path,{},status=403)
        for headers in ({'X-CSRF':'inválido'}, {'Origin':'https://other.invalid'}):
            async with a.post('/api/v1/drawings',json={'operations':[[0,4,[[5,6]]]]},
                              headers=headers) as response:
                self.assertIn(response.status,(401,403))
        self.assertEqual((await self.api(a,'drawings'))['rows'],[])
        self.assertEqual((await self.api(a,"search?q=%27%25"))['rows'],[])
        await self.api(a,'me/avatar',b'<svg></svg>',status=400)
        await self.api(a,'drawings',dict(operations=[[2,4,[['1',2]]]]),status=400)
        self.assertFalse((await self.api(a,'posts'))['rows'])

    async def test_pagination_boundary(self):
        a = await self.account('Pintor')
        uid = (await self.api(a,'me'))['id']

        def insert(db):
            for i in range(21):
                record=db.execute("""INSERT INTO drawings(author,operations,revision,createdAt,updatedAt)
                    VALUES(?,?,1,?,?)""",(uid,b'[[0,4,[[1,1]]]]',i,i))
                db.execute("""INSERT INTO mural_posts(drawing,title,titleKey,state,publishedAt,updatedAt)
                    VALUES(?,?,?,'visible',?,?)""",(record.lastrowid,str(i),str(i),i,i))
        await self.service.db.write(insert)
        first=await self.api(a,'posts')
        second=await self.api(a,'posts?page=2')
        self.assertTrue(first['hasMore'])
        self.assertFalse(second['hasMore'])
        self.assertEqual([len(first['rows']),len(second['rows'])],[20,1])
        await self.api(a,'posts/'+str(second['rows'][0]['id']),{},'DELETE')
        self.assertFalse((await self.api(a,'posts'))['hasMore'])

    async def receive(self,ws,kind):
        for _ in range(30):
            msg = await ws.receive_json(timeout=3)
            if msg['type']==kind:
                return msg
        self.fail(kind)

    async def connect(self,client,code):
        ws=await client.ws_connect('/ws/v1')
        self.addAsyncCleanup(ws.close)
        await ws.send_json(dict(type="sync",v=1,room=code,csrf=client.headers['X-CSRF']))
        return ws

    async def test_multiplayer(self):
        a,b = await self.account('Alice'), await self.account('Bruno')
        code = (await self.api(a,'rooms'))['rooms'][0]['publicKey']
        path='rooms/'+code+'/join'
        for client in (a,b):
            await self.api(client,path,{})
        m = self.service.games[code]
        stamp = [100.]
        m.clock=lambda:stamp[0]
        m.cfg['target']=50
        x,y = await self.connect(a,code),await self.connect(b,code)
        for ws in (x,y):
            await ws.send_json(dict(type='ready',seq=1,v=1))
        async def phase(ws,name):
            for _ in range(20):
                event = await self.receive(ws,'state')
                if event['phase']==name:
                    return event
            self.fail(name)
        await phase(x,'countdown')
        stamp[0]+=6
        start = await phase(x,'drawing')
        self.assertTrue(start['word'])
        self.assertIsNone((await phase(y,'drawing'))['word'])
        rid=start['round']
        await y.send_json(dict(type='begin',round=rid,seq=2,v=1,points=[[0,0]],color=2,width=4))
        await self.receive(y,'error')
        await x.send_json(dict(type='begin',round=rid,seq=2,v=1,points=[[11,12]],color=2,width=4))
        self.assertEqual((await self.receive(y,'begin'))['points'],[[11,12]])
        await x.send_json(dict(type='fill',round=rid,seq=3,v=1,points=[[60,70]],color=4))
        self.assertEqual(await self.receive(y,'fill'), dict(type='fill',points=[[60,70]],color=4,version=m.version))
        self.assertEqual(m.board[-1],[4,0,[[60,70]]])
        await x.send_json(dict(type='undo',round=rid,seq=4,v=1))
        self.assertEqual((await self.receive(y,'undo'))['type'], 'undo')
        self.assertEqual(m.board[-1],[2,4,[[11,12]]])
        await x.send_json(dict(type='redo',round=rid,seq=5,v=1))
        redone = await self.receive(y,'redo')
        self.assertEqual(redone['stroke'],[4,0,[[60,70]]])
        self.assertEqual(m.board[-1],[4,0,[[60,70]]])
        await y.send_json(dict(type='chat',seq=3,v=1,text="boa sorte"))
        message = await self.receive(x,'chat')
        self.assertEqual(message['text'],'boa sorte')
        await self.api(a,'cases',dict(kind='report',target='message',id=message['id'],body='Exemplo'))
        await y.close()
        y=await self.connect(b,code)
        self.assertEqual(json.loads((await self.receive(y,'board'))['part'])[0][2],[[11,12]])
        self.assertIsNone((await phase(y,'drawing'))['word'])
        await y.send_json(dict(type='score',v=1,seq=1,score=9999,round=rid))
        await self.receive(y,'error')
        await y.send_json(dict(type='guess',v=1,seq=2,text="outra palavra",round=rid))
        self.assertFalse((await self.receive(y,'answer'))['correct'])
        for i in range(4):
            source,target=(x,y) if i%2==0 else (y,x)
            if i:
                stamp[0]+=11
                start=await phase(source,'drawing')
                await phase(target,'drawing')
            cmd=dict(type='guess',v=1,seq=10+i,text=start['word'].upper(),round=start['round'])
            if i==0:
                from unittest.mock import patch
                original=self.service.db.write
                async def fail_commit(fn):
                    if fn.__name__=="commit":
                        raise sqlite3.OperationalError("disco temporariamente indisponível")
                    return await original(fn)
                with patch.object(self.service.db,"write",fail_commit):
                    await target.send_json(cmd)
                    paused=await phase(target,'saving')
                    self.assertIsNone(paused['word'])
                    self.assertEqual(await self.service.db.query("SELECT count(*) FROM scores"),[(0,)])
                stamp[0]+=6
            else:
                await target.send_json(cmd)
            self.assertTrue((await self.receive(target,'answer'))['correct'])
            self.assertEqual((await self.receive(target,'ack'))['seq'],cmd['seq'])
            await target.send_json(cmd)
            self.assertEqual((await self.receive(target,'ack'))['seq'],cmd['seq'])
            await phase(source,'interval')
        self.assertEqual(await self.service.db.query("SELECT count(*),sum(points) FROM scores"),[(8,100)])
        self.assertEqual((await self.api(a,'ranking'))['rows'][0]['wins'],1)
        self.assertEqual((await self.api(a,'users/Alice'))['points'],50)
        art = (await self.api(a,'drawings'))['rows'][0]
        await self.api(a,'posts',dict(drawing=art['id']))
        self.assertEqual(len((await self.api(b,'posts?kind=game'))['rows']),1)
        game_id = (await self.service.db.query("SELECT id FROM games"))[0][0]
        review_a = await self.api(a, f"games/{game_id}/drawings")
        self.assertEqual(review_a["game"], game_id)
        self.assertEqual([item["ordinal"] for item in review_a["drawings"]], [1])
        self.assertTrue(all(item["word"] and item["operations"] for item in review_a["drawings"]))
        review_b = await self.api(b, f"games/{game_id}/drawings")
        self.assertEqual(review_b["drawings"], [])
        outsider = await self.client()
        self.assertEqual((await self.api(outsider, f"games/{game_id}/drawings"))["drawings"], [])
        copied = await self.api(a, "drawings", dict(operations=review_a["drawings"][0]["operations"]))
        self.assertGreater(copied["id"], art["id"])
        await self.api(a, "games/999999/drawings", status=404)
        stamp[0]+=11
        await phase(x,'result')
        stamp[0]+=11
        await phase(x,'waiting')
        self.assertFalse(await self.service.db.query("PRAGMA foreign_key_check"))
