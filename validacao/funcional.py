"""Teste independente. Executar da raiz com Playwright e Chrome instalados."""
import os
import re
import socket
import sqlite3
from contextlib import closing
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect


def verify(browser, origin, box):
    errors = []
    a, b = browser.new_context().new_page(), browser.new_context().new_page()
    for page in (a,b):
        page.set_default_timeout(6000)
        page.on('pageerror',lambda err: errors.append(str(err)))
        page.on('response',lambda r: print('HTTP',r.status,r.url) if r.status>=400 else None)
        page.goto(origin)
        page.wait_for_selector('[data-room]')
    a.goto(origin+'/cadastro/')
    inputs = a.locator('form.fields input')
    inputs.first.wait_for()
    for field,value in zip(inputs.all(),['Ana','ana@example.org','ana@example.org','Ana','Senha_teste123','Senha_teste123']):
        field.fill(value)
    a.check('.accept input')
    a.click('.fields .orange')
    a.get_by_text('Cadastro realizado').wait_for()
    a.get_by_text('Sua conta já está ativa',exact=False).wait_for()
    a.goto(origin)
    a.fill('.login input:first-child','Ana')
    a.fill('.login input[type=password]','Senha_teste123')
    a.click('.login .orange')
    a.wait_for_selector('#logout')
    a.goto(origin+'/praticar/')
    draw(a)
    a.click('#fill')
    a.locator('#palette button').nth(7).click()
    paper_box = a.locator('#paper').bounding_box()
    a.mouse.click(paper_box['x'] + paper_box['width'] * 0.8, paper_box['y'] + paper_box['height'] * 0.8)
    yellow = "(() => { const c=document.querySelector('#paper'), d=c.getContext('2d').getImageData(0,0,c.width,c.height).data; let n=0; for(let i=0;i<d.length;i+=4) if(d[i]>220&&d[i+1]>180&&d[i+2]<80) n++; return n>1000 })()"
    a.wait_for_function(yellow)
    a.click('#undo')
    a.wait_for_function("(() => { const c=document.querySelector('#paper'), d=c.getContext('2d').getImageData(0,0,c.width,c.height).data; let n=0; for(let i=0;i<d.length;i+=4) if(d[i]>220&&d[i+1]>180&&d[i+2]<80) n++; return n<100 })()")
    a.click('#redo')
    a.wait_for_function(yellow)
    a.click('#pencil')
    with a.expect_download(timeout=6000) as download:
        a.click('#export')
    assert download.value.suggested_filename == 'desenho.png'
    a.click('#save')
    a.click('dialog a')
    a.wait_for_selector('#mine canvas')
    with a.expect_download(timeout=6000) as download:
        a.click('#mine [data-export="png"]')
    assert download.value.suggested_filename.endswith('.png')
    with a.expect_download(timeout=6000) as download:
        a.click('#mine [data-export="jpeg"]')
    assert download.value.suggested_filename.endswith('.jpeg')
    a.click('#mine a:has-text("Abrir cópia")')
    a.wait_for_url('**/praticar/?id=*')
    a.wait_for_selector('#paper')
    a.wait_for_function("() => { const c=document.querySelector('#paper'), d=c.getContext('2d').getImageData(100,100,200,100).data; for(let i=0;i<d.length;i+=4) if(d[i]<80&&d[i+1]<80&&d[i+2]<80) return true; return false }")
    a.wait_for_function(yellow)
    a.go_back()
    a.wait_for_selector('#mine canvas')
    a.once('dialog',lambda diag:diag.accept('Meu desenho'))
    a.click('#mine [data-publish]')
    a.get_by_text('Publicado',exact=False).wait_for()
    b.goto(origin+'/destaques/')
    b.click('.gallery button')
    b.wait_for_selector('dialog canvas')
    print('Cadastro, login, desenho livre e publicação OK')
    for page in (a,b):
        page.goto(origin)
        page.locator('[data-room]').first.click()
        if page is b:
            page.fill('#nick','Beto')
        page.click('#play .orange')
        page.wait_for_selector('#players p')
        page.click('#ready')
    a.wait_for_selector('#brush',timeout=10000)
    b.wait_for_selector('#guess')
    word = a.inner_text('#phase').split(' · ')[3]
    assert word not in b.inner_text('#phase')
    draw(a)
    expect(b.locator('#paper')).to_be_visible()
    b.wait_for_timeout(500)
    dark = "c=>{const d=c.getContext('2d').getImageData(100,100,200,100).data; for(let i=0;i<d.length;i+=4) if(d[i]<80&&d[i+1]<80&&d[i+2]<80) return true; return false}"
    assert b.locator('#paper').evaluate(dark)
    a.click('#fill')
    a.locator('#palette button').nth(8).click()
    paper_box = a.locator('#paper').bounding_box()
    a.mouse.click(paper_box['x'] + paper_box['width'] * 0.8, paper_box['y'] + paper_box['height'] * 0.8)
    green = "() => { const c=document.querySelector('#paper'), d=c.getContext('2d').getImageData(0,0,c.width,c.height).data; let n=0; for(let i=0;i<d.length;i+=4) if(d[i]<100&&d[i+1]>100&&d[i+2]<80) n++; return n>1000 }"
    b.wait_for_function(green, timeout=6000)
    a.click('#undo')
    b.wait_for_function("() => { const c=document.querySelector('#paper'), d=c.getContext('2d').getImageData(0,0,c.width,c.height).data; let n=0; for(let i=0;i<d.length;i+=4) if(d[i]<100&&d[i+1]>100&&d[i+2]<80) n++; return n<100 }", timeout=6000)
    a.click('#redo')
    b.wait_for_function(green, timeout=6000)
    a.click('#pencil')
    b.reload()
    b.wait_for_selector('#players p')
    assert b.locator('#paper').evaluate(dark)
    b.wait_for_function(green, timeout=6000)
    b.fill('#say input','Olá!')
    b.click('#say button')
    a.locator('#log p').wait_for()
    b.fill('#guess input',word)
    b.click('#guess button')
    expect(a.locator('#phase')).to_contain_text('Intervalo')
    expect(a.locator('#players')).to_contain_text('5 pts')
    b.click('#leave')
    b.wait_for_selector('[data-room]')
    assert not errors,errors
    print('Dois navegadores, quadro, reconexão, chat e pontos OK')
    a.click('#leave')
    a.wait_for_selector('#logout')
    check_portal(a,b,origin,box)
    assert not errors,errors


def check_portal(a,b,origin,box):
    a.click('.account a[href="/perfil/Ana"]')
    a.click('#edit')
    a.fill('#profile [name=name]','Ana Privada')
    a.fill('#profile [name=current]','Senha_teste123')
    a.click('#profile button')
    a.get_by_text('Ana Privada').wait_for()
    a.click('#edit')
    a.set_input_files('#avatar input','revival/static/img/logoGtc10.png')
    a.click('#avatar button')
    a.wait_for_selector('img.avatar')
    b.goto(origin+'/perfil/Ana')
    b.wait_for_selector('img.avatar')
    assert 'Ana Privada' not in b.inner_text('article')
    a.goto(origin)
    a.click('#play [data-later="Criar Sala"]')
    a.fill('#config [name=name]','Sala fechada')
    a.select_option('#config [name=categories]','3')
    a.select_option('#config [name=visibility]','private')
    a.select_option('#config [name=toolkit]','basic')
    a.fill('#config [name=target]','50')
    a.fill('#config [name=drawSec]','30')
    a.fill('#config [name=intervalSec]','5')
    a.fill('#config [name=password]','apenas-local')
    a.click('#config button')
    a.click('#editRoom')
    a.fill('#config [name=name]','Amigos da Ana')
    a.click('#config button')
    expect(a.locator('dialog dl')).to_contain_text('Amigos da Ana')
    url=a.input_value('dialog input[readonly]')
    b.goto(origin)
    b.click('[data-tab="1"]')
    assert 'Amigos da Ana' not in b.inner_text('#rooms')
    b.goto(url)
    b.fill('#join [name=nick]','Beto')
    b.fill('#join [name=password]','senha-errada')
    b.click('#join button')
    b.wait_for_selector('#join .form-error')
    assert b.input_value('#join [name=nick]')=='Beto'
    b.fill('#join [name=password]','apenas-local')
    b.click('#join button')
    b.wait_for_selector('#players p')
    b.click('#leave')
    b.wait_for_selector('#rooms')
    a.click('#close')
    a.goto(origin)
    a.click('[data-tab="1"]')
    a.fill('#filter','amigos')
    a.select_option('#theme','3')
    expect(a.locator('[data-room]')).to_have_count(1)
    a.select_option('#theme','1')
    expect(a.locator('[data-room]')).to_have_count(0)
    print('Perfil, avatar, criação, edição, filtros e senha de sala OK')
    b.goto(origin+'/cadastro/')
    fields=b.locator('form.fields input')
    fields.first.wait_for()
    for field,value in zip(fields.all(),['Beto','b@example.org','b@example.org','Beto','Senha_teste123','Senha_teste123']):
        field.fill(value)
    b.check('.accept input')
    b.click('.fields .orange')
    b.get_by_text('Cadastro realizado').wait_for()
    b.goto(origin)
    b.fill('.login input:first-child','Beto')
    b.fill('.login input[type=password]','Senha_teste123')
    b.click('.login .orange')
    b.wait_for_selector('#logout')
    b.fill('article .search input[type=search]','Meu desenho')
    b.click('article .search button')
    b.click('#found button')
    b.click('[data-report=post]')
    b.fill('#report textarea','Revisar publicação')
    b.click('#report button')
    b.get_by_text('Pedido registrado').wait_for()
    b.goto(origin+'/contato/')
    b.fill('.contact input:first-of-type:not([type])','Visitante')
    b.fill('.contact [type=email]','b@example.org')
    b.fill('.contact textarea','Dúvida sobre o mural')
    b.click('.contact .orange')
    b.get_by_text('Mensagem registrada').wait_for()
    b.goto(origin+'/moderacao/')
    b.get_by_text('Acesso restrito').wait_for()
    # Concede o papel exclusivamente na base temporária deste processo.
    with closing(sqlite3.connect(box.parent/'test.db')) as db:
        with db:
            db.execute("UPDATE users SET role='moderator' WHERE name='Ana Privada'")
    a.goto(origin+'/moderacao/')
    expect(a.locator('#cases form')).to_have_count(2)
    a.select_option('#cases form:first-child select','hide')
    a.fill('#cases form:first-child input','Ocultado na revisão')
    a.once('dialog',lambda dialog:dialog.accept())
    a.click('#cases form:first-child button')
    expect(a.locator('#cases form')).to_have_count(1)
    b.goto(origin+'/destaques/')
    b.get_by_text('Sem desenhos publicados.',exact=True).first.wait_for()
    print('Busca, denúncia, permissão, contato e moderação OK')
    check_match(a,b,url,origin)
    b.goto(origin)
    b.click('#logout')
    b.click('[data-later="Esqueci minha senha"]')
    b.fill('#recover input','b@example.org')
    b.click('#recover button')
    b.get_by_text('Pedido recebido').wait_for()
    b.goto(next(box.glob('*.txt')).read_text(encoding='utf8').splitlines()[1])
    for field in ('password','confirmPassword'):
        b.fill('#confirm [name='+field+']','Outra_senha456')
    b.click('#confirm button')
    b.get_by_text('Concluído').wait_for()
    b.click('#close')
    b.fill('.login input:first-child','Beto')
    b.fill('.login input[type=password]','Outra_senha456')
    b.click('.login .orange')
    b.wait_for_selector('#logout')
    other=b.context.new_page()
    other.goto(origin+'/meus-desenhos/')
    other.wait_for_selector('#mine')
    b.click('#logout')
    other.get_by_text('Acesso restrito').wait_for(timeout=6000)
    print('Recuperação, login, logout e sincronização entre abas OK')


def check_match(a,b,url,origin):
    output=Path('data/visual/integracao')
    output.mkdir(parents=True,exist_ok=True)
    for page in (a,b):
        page.goto(url)
        page.fill('#join [name=password]','apenas-local')
        page.click('#join button')
        page.wait_for_selector('#players p')
        page.click('#ready')
    turns=0
    for turn in range(10):
        for page in (a,b):
            expect(page.locator('#phase')).to_have_text(
                re.compile(r'^(Desenhando|Resultado)'),timeout=11000)
        if a.inner_text('#phase').startswith('Resultado'):
            break
        artist,guesser=(a,b) if turn%2==0 else (b,a)
        assert artist.locator('#brush').is_visible()
        assert artist.locator('#undo').count()==0
        assert guesser.locator('#guess').is_visible()
        word=artist.inner_text('#phase').split(' · ')[3]
        assert word not in guesser.inner_text('#phase')
        draw(artist)
        if not turn:
            for _ in range(50):
                if guesser.locator('#paper').evaluate("c=>c.getContext('2d').getImageData(100,100,200,100).data.some(v=>v<230)"):
                    break
                guesser.wait_for_timeout(50)
            else:
                raise AssertionError('Traço ausente no segundo cliente')
            artist.screenshot(path=output/'desenho.png',full_page=True)
            guesser.screenshot(path=output/'resposta.png',full_page=True)
        guesser.fill('#guess input',word)
        guesser.click('#guess button')
        for page in (a,b):
            expect(page.locator('#phase')).to_contain_text('Intervalo')
        turns+=1
    assert turns>=4
    expect(a.locator('#phase')).to_contain_text('Vencedor:')
    assert a.inner_text('#phase').split('Vencedor: ')[1].split(' · ')[0] in ('Ana','Beto')
    a.screenshot(path=output/'resultado.png',full_page=True)
    a.wait_for_selector('#review', state='visible')
    a.click('#review')
    a.wait_for_selector('#reviewList canvas')
    expect(a.locator('#reviewList canvas')).to_have_count(3)
    a.locator('#reviewList button').first.click()
    a.wait_for_function("() => document.querySelector('#reviewList button').textContent === 'Salvo em Meus Desenhos'")
    a.keyboard.press('Escape')
    a.wait_for_function("!document.querySelector('dialog').open")
    for page in (a,b):
        page.click('#leave')
        page.wait_for_selector('#rooms')
    a.goto(origin+'/perfil/Ana')
    expect(a.locator('article')).to_contain_text('Fora do ranking')
    b.goto(origin+'/perfil/Ana')
    expect(b.locator('article')).to_contain_text('Sem partidas')
    b.goto(origin+'/rank/dia/')
    expect(b.locator('#rankingRows')).to_contain_text('Sem resultados')
    print('Sala privada, turnos, resultado, histórico privado e exclusão do ranking OK',turns)


def draw(page):
    page.locator('#paper').evaluate("el=>el.scrollIntoView({block:'center'})")
    rect=page.locator('#paper').bounding_box()
    page.mouse.move(rect['x']+110,rect['y']+120)
    page.mouse.down()
    page.mouse.move(rect['x']+250,rect['y']+140,steps=8)
    page.mouse.up()


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    origin=f'http://127.0.0.1:{port}'
    box=Path(tmp)/'mailbox'
    env=dict(os.environ,REVIVAL_PORT=str(port),REVIVAL_ORIGIN=origin,REVIVAL_MAILBOX=str(box),
             REVIVAL_DB=str(Path(tmp)/'test.db'),REVIVAL_HOST='127.0.0.1',REVIVAL_ENV='development')
    python='.venv/Scripts/python.exe' if os.name=='nt' else '.venv/bin/python'
    process=subprocess.Popen([python,'-m','revival'],env=env,stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                with urlopen(origin+'/health',timeout=.25):
                    break
            except OSError:
                time.sleep(.1)
        browser=pw.chromium.launch(channel=os.getenv('REVIVAL_BROWSER','chrome'))
        try:
            verify(browser,origin,box)
        finally:
            browser.close()
    finally:
        process.terminate()
        process.wait()
