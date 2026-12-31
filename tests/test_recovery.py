"""Teste de processo em Windows/Linux. Apenas arquivos e clientes descartáveis."""
import asyncio
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from aiohttp import ClientSession, CookieJar, ClientError

try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin


class Recovery(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / 'portal.sqlite3'
        self.box = self.root / 'mail'
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port = sock.getsockname()[1]
        self.origin = f'http://127.0.0.1:{port}'
        self.env = dict(os.environ, REVIVAL_HOST='127.0.0.1', REVIVAL_PORT=str(port),
                        REVIVAL_ORIGIN=self.origin, REVIVAL_DB=str(self.db),
                        REVIVAL_ENV='development', REVIVAL_MAILBOX=str(self.box))
        self.cmd = [sys.executable, '-m', 'revival']
        self.addCleanup(self.stop)
        await self.start()
        await bootstrap_admin(self.origin + "/", self.origin)

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=10)

    async def start(self):
        self.proc = subprocess.Popen(self.cmd,env=self.env,stderr=subprocess.DEVNULL)
        async with ClientSession() as probe:
            for _ in range(100):
                try:
                    async with probe.get(self.origin+'/health') as response:
                        if response.status == 200:
                            return
                except ClientError:
                    pass
                await asyncio.sleep(.1)
        self.fail('Servidor temporário indisponível')

    async def cli(self,*args):
        return (await asyncio.to_thread(subprocess.check_output,self.cmd+list(args),
                                        env=self.env,text=True)).strip()

    async def call(self,client,path,data=None,method=None):
        async with client.request(method or ('GET' if data is None else 'POST'),
                                  '/api/v1/'+path,json=data) as res:
            body=await res.json()
            self.assertEqual(res.status,200,(path,body))
            if 'csrf' in body:
                client.headers['X-CSRF']=body['csrf']
            return body

    async def register(self,nick):
        client=ClientSession(base_url=self.origin,cookie_jar=CookieJar(unsafe=True),
                             headers={'Origin':self.origin})
        self.addAsyncCleanup(client.close)
        await self.call(client,'session')
        address=nick+'@example.org'
        creds=dict(nick=nick,password='senha-provisoria')
        await self.call(client,'users',dict(**creds,name=nick,email=address,confirmEmail=address,
                                            confirmPassword=creds['password'],accepted=True))
        await self.call(client,'sessions',creds)
        return client

    async def wait_state(self,ws,phases):
        async with asyncio.timeout(15):
            while True:
                event=await ws.receive_json()
                if event['type']=='error':
                    self.fail(event)
                if event['type']=='state' and event['phase'] in phases:
                    return event

    async def test_completed_then_crash_and_restore(self):
        clients=[await self.register(name) for name in ('Alice','Bruno')]
        self.stop()
        await self.cli('moderator','Alice')
        await self.start()
        a,b=clients
        room=(await self.call(a,'rooms'))['rooms'][0]
        code=room['publicKey']
        await self.call(a,'rooms/'+code,dict(room,target=50,intervalSec=5,drawSec=30),'PATCH')
        sockets=[]
        for client in clients:
            await self.call(client,'rooms/'+code+'/join',{})
            ws=await client.ws_connect('/ws/v1')
            sockets.append(ws)
            await ws.send_json(dict(v=1,type='sync',csrf=client.headers['X-CSRF'],room=code))
            await self.wait_state(ws,{'waiting'})
        for ws in sockets:
            await ws.send_json(dict(v=1,type='ready',seq=1))
        artists=[]
        for i in range(10):
            views=await asyncio.gather(*(self.wait_state(ws,{'drawing','result'}) for ws in sockets))
            self.assertEqual(views[0]['phase'],views[1]['phase'])
            if views[0]['phase']=='result':
                break
            artist=next(k for k,v in enumerate(views) if v['word'])
            artists.append(artist)
            self.assertIsNone(views[1-artist]['word'])
            rid=views[artist]['round']
            await sockets[artist].send_json(dict(v=1,type='begin',seq=i+2,round=rid,
                                                 color=1,width=4,points=[[12,22]]))
            while (await sockets[1-artist].receive_json(timeout=5))['type']!='begin':
                pass
            await sockets[1-artist].send_json(dict(v=1,type='guess',seq=i+2,round=rid,text=views[artist]['word']))
            intervals=await asyncio.gather(*(self.wait_state(ws,{'interval'}) for ws in sockets))
            self.assertEqual(intervals[0]['players'],intervals[1]['players'])
        self.assertEqual(views[0]['phase'],'result')
        self.assertEqual(artists[:2],[0,1])
        before=await self.call(b,'ranking?period=all')
        self.assertEqual(sum(r['wins'] for r in before['rows']),1)
        self.assertGreaterEqual(before['rows'][0]['points'],50)
        history=await self.call(a,'users/Alice')
        self.assertEqual(history['games'],1)
        entry=(await self.call(a,'drawings'))['rows'][0]
        await self.call(a,'posts',dict(drawing=entry['id']))
        backup=await self.cli('backup')
        for ws in sockets:
            await self.wait_state(ws,{'waiting'})
            await ws.send_json(dict(v=1,type='ready',seq=50))
        await self.wait_state(sockets[0],{'drawing'})
        self.stop()
        for ws in sockets:
            await ws.close()
        await self.start()
        self.assertEqual((await self.call(a,'me'))['nick'],'Alice')
        self.assertEqual(before,await self.call(b,'ranking?period=all'))
        viewed = await self.call(b,'users/Alice')
        for key in ('id','nick','avatar','createdAt','points','wins','games','history'):
            self.assertEqual(history[key],viewed[key],key)
        self.assertEqual(viewed['relationship'],'none')
        self.assertEqual((await self.call(b,'rooms/'+code))['occupied'],0)
        self.assertEqual(len((await self.call(b,'posts?kind=game'))['rows']),1)
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT state FROM games ORDER BY id').fetchall(),
                             [('finished',),('interrupted',)])
            self.assertEqual(conn.execute("SELECT count(*) FROM game_rounds WHERE state='cancelled'").fetchone(),(1,))
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(),[])
        self.stop()
        target=self.root/'restored.db'
        await self.cli('restore',backup,str(target))
        self.env['REVIVAL_DB']=str(target)
        await self.start()
        self.assertEqual(before,await self.call(a,'ranking?period=all'))
        restored=await self.call(a,'users/Alice')
        for key in ('id','nick','avatar','createdAt','points','wins','games','history'):
            self.assertEqual(history[key],restored[key],key)
        self.assertEqual(len((await self.call(b,'posts?kind=game'))['rows']),1)
