import base64
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import server


CONTACT={'name':'Клиент','phone':'+79000000000','email':'client@example.invalid'}
CARD={'nmID':'1001','cardKey':'1001','sku':'1001','title':'Антимоль спрей','description':'Защищает одежду от моли.','characteristics':[{'name':'Форма','value':['спрей']}]}
SELECTED={'query':'средство от моли','wbCount':100,'ozonCount':60,'relevanceReason':'Назначение подтверждено описанием','source':'mpstats-expanding'}
FINAL={'selected':[SELECTED],'removal':[],'semanticCore':{'current':[],'rankedKeywords':[],'allKeywords':[SELECTED]}}


class ContentWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'test.sqlite3'
        self.patches=[patch.object(server,'DB_PATH',self.path),patch.object(server,'start_workflow_worker'),
                      patch.object(server,'start_semantic_worker'),patch.object(server,'content_reoptimization_configured',return_value=True),
                      patch.dict(os.environ,{server.SECRET_KEY_ENV:base64.urlsafe_b64encode(b'1'*32).decode()})]
        for p in self.patches:p.start()
        server.init_db()
        with server.connect_db() as db:
            for login,role in [('account','manager'),('other','manager'),('tech','tech'),('admin','admin'),('lead','manager')]:
                db.execute('INSERT INTO users(login,password_hash,full_name,role,user_role,access_level) VALUES(?,?,?,?,?,?)',(login,'x',login,role,role,'all' if login=='lead' else 'overview'))
            self.users={r['login']:dict(r) for r in db.execute('SELECT * FROM users')}
        self.portal=server.create_portal('WB','Wildberries','full','account',{'manager':'account','tech':'tech','lead':'lead'})
        self.ozon=server.create_portal('Ozon','Ozon','full','account',{'manager':'account','tech':'tech'})
        self.other=server.create_portal('Other','Wildberries','full','other',{'manager':'other','tech':'tech'})
        with server.connect_db() as db:
            db.execute('UPDATE portals SET cards_snapshot_json=?',(json.dumps([CARD]),))

    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()

    def plan(self,portal=None,**extra):
        payload={'requestId':'plan-1','title':'Ноябрь','start':'2026-11-09','end':'2026-11-30','tasks':['semantic_core_collection','content'],'cardKeys':['1001'],'assignee':'tech','contact':CONTACT,**extra}
        return server.workflow_create_plan(portal or self.portal,payload,self.users['other' if portal==self.other else 'account'])

    def list(self,portal=None,user='account'):
        return server.workflow_list(portal or self.portal,self.users[user])

    def batch(self,kind='semantic',portal=None):
        return next(b for b in self.list(portal,'other' if portal==self.other else 'account')['batches'] if b['kind']==kind)

    def approve_plan(self,plan,portal=None):
        proof={'name':'approval.txt','dataUrl':'data:text/plain;base64,'+base64.b64encode(b'Client approved').decode(),'size':15}
        return server.workflow_approve_plan(portal or self.portal,{'periodId':plan['periodId'],'version':1,'day':'2026-11-09','proof':proof},self.users['account'])

    def reviewed_semantic(self,portal=None,*,review=True):
        portal=portal or self.portal
        plan=self.plan(portal)
        batch=self.batch(portal=portal)
        server.workflow_schedule_task(portal,{'batchId':batch['id'],'day':'2026-11-09','minutes':30},self.users['tech'])
        with server.connect_db() as db:
            db.execute("UPDATE workflow_cards SET state='ready' WHERE batch_id=?",(batch['id'],))
            if portal==self.ozon:
                sem={'cardKey':'1001','final':[SELECTED],'finalSelection':{'current':[],'selected':[SELECTED],'removal':[]}}
                db.execute('INSERT INTO ozon_semantic_drafts(portal_id,card_key,payload_json) VALUES(?,?,?)',(portal,'1001',json.dumps(sem)))
            else:
                db.execute('INSERT INTO card_drafts(portal_id,card_key,payload_json) VALUES(?,?,?)',(portal,'1001',json.dumps({'meta':{'semanticCoreFinal':FINAL}})))
        if not review:
            return plan,batch,None
        server.workflow_review_card(portal,{'batchId':batch['id'],'cardKey':'1001'},self.users['tech'])
        files=server.workflow_export_files(portal,{'batchId':batch['id']},self.users['tech'])
        return plan,batch,files['fileIds'][0]

    def file(self,file_id):
        with server.connect_db() as db:return dict(db.execute('SELECT * FROM workflow_files WHERE id=?',(file_id,)).fetchone())

    def test_plan_is_atomic_idempotent_and_contacts_and_scope_are_required(self):
        with self.assertRaisesRegex(ValueError,'contacts_required'):self.plan(contact={})
        with server.connect_db() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM workflow_plans').fetchone()[0],0)
        plan=self.plan()
        self.assertEqual(self.plan(),plan)
        self.assertEqual(len(self.list()['plans']),1)
        self.assertEqual({b['kind'] for b in self.list()['batches']},{'semantic','content'})
        with self.assertRaisesRegex(ValueError,'card_not_found'):self.plan(requestId='bad-scope',cardKeys=['9999'])
        self.assertEqual(len(self.list()['plans']),1)

    def test_account_plan_approval_needs_evidence_and_lead_cannot_approve(self):
        plan=self.plan()
        with self.assertRaisesRegex(ValueError,'proof_required'):
            server.workflow_approve_plan(self.portal,{'periodId':plan['periodId'],'version':1,'day':'2026-11-09'},self.users['account'])
        for login in ('tech','lead'):
            with self.assertRaises(PermissionError):server.workflow_approve_plan(self.portal,{'periodId':plan['periodId'],'version':1},self.users[login])
        self.approve_plan(plan)
        public=self.list()['plans'][0]
        self.assertEqual(public['status'],'approved')
        self.assertNotIn('dataUrl',public['approval']['proof'])
        with self.assertRaises(PermissionError):server.workflow_list(self.portal,self.users['other'])

    def test_reassigns_one_task_with_calendar_and_frozen_content_in_both_marketplaces(self):
        second_card = {**CARD, 'nmID': '1002', 'sku': '1002', 'cardKey': '1002'}
        with server.connect_db() as db:
            db.execute("UPDATE users SET user_role='tech',access_level='overview' WHERE login='lead'")
            replacement = dict(db.execute("SELECT * FROM users WHERE login='lead'").fetchone())
            db.execute("INSERT INTO portal_members(portal_id,user_login,project_role) VALUES(?,'lead','lead')", (self.ozon,))
            db.execute('UPDATE portals SET cards_snapshot_json=?', (json.dumps([CARD, second_card]),))

        markets = ((self.portal, 'account', '2026-11-09', '2026-11-10'),
                   (self.ozon, 'admin', '2026-11-11', '2026-11-12'))
        for portal, actor, scheduled, pending in markets:
            with self.subTest(portal=portal, actor=actor):
                self.plan(portal, cardKeys=['1002', '1001'])
                batch = self.batch('content', portal)
                batch_id = batch['id']
                server.workflow_schedule_task(portal, {
                    'batchId': batch_id, 'day': scheduled, 'minutes': 75, 'startTime': '10:00',
                }, self.users['tech'])
                server.workflow_calendar_assign_day(portal, {'taskId': batch_id, 'day': pending}, self.users['account'])
                with server.connect_db() as db:
                    db.execute("UPDATE workflow_batches SET status='review' WHERE id=?", (batch_id,))
                    db.execute("UPDATE workflow_cards SET state='generated',result_json=? WHERE batch_id=?",
                               (json.dumps({'description': 'Готовое описание'}), batch_id))
                    db.execute('INSERT INTO workflow_content_semantics VALUES(?,?,?)', (batch_id, '1001', json.dumps([SELECTED, [], []])))
                    cards_before = db.execute('SELECT * FROM workflow_cards WHERE batch_id=? ORDER BY position', (batch_id,)).fetchall()
                    semantics_before = db.execute('SELECT * FROM workflow_content_semantics WHERE batch_id=?', (batch_id,)).fetchall()

                payload = {'batchId': batch_id, 'assignee': 'lead', 'generation': batch['generation'], 'previousAssignee': 'tech'}
                expected = {'reassigned': True, 'assignee': 'lead'}
                self.assertEqual(server.workflow_reassign_task(portal, payload, self.users[actor]), expected)
                self.assertEqual(server.workflow_reassign_task(portal, payload, self.users[actor]), expected)
                with self.assertRaises(PermissionError):
                    server.workflow_list(portal, self.users['tech'], batch_id)
                detail = server.workflow_list(portal, replacement, batch_id)['batch']
                self.assertEqual((detail['assignee'], detail['generation'], detail['status']), ('lead', batch['generation'], 'review'))
                self.assertEqual([row['cardKey'] for row in detail['cards']], ['1002', '1001'])
                self.assertEqual([(row['assignee'], row['day'], row['minutes']) for row in detail['schedule']], [('lead', scheduled, 75)])
                self.assertEqual([(row['assignee'], row['day']) for row in detail['plannedDays']], [('lead', pending)])
                self.assertEqual(self.batch('semantic', portal)['assignee'], 'tech')
                self.assertEqual(self.list(portal)['plans'][0]['assignee'], 'tech')
                with server.connect_db() as db:
                    self.assertEqual(cards_before, db.execute('SELECT * FROM workflow_cards WHERE batch_id=? ORDER BY position', (batch_id,)).fetchall())
                    self.assertEqual(semantics_before, db.execute('SELECT * FROM workflow_content_semantics WHERE batch_id=?', (batch_id,)).fetchall())
                    event, = db.execute("SELECT actor,details_json FROM workflow_events WHERE batch_id=? AND action='task_reassigned'", (batch_id,)).fetchall()
                    self.assertEqual((event['actor'], json.loads(event['details_json'])), (actor, {'assignee': 'lead', 'previousAssignee': 'tech'}))
                    self.assertEqual(server.workflow_calendar_load(db, 'tech', scheduled), 0)
                    self.assertEqual(server.workflow_calendar_load(db, 'lead', scheduled), 75)

    def test_reassign_rechecks_scope_and_keeps_old_assignment_on_calendar_conflict(self):
        self.plan()
        self.plan(self.ozon, assignee='admin')
        batch, busy = self.batch('content'), self.batch('content', self.ozon)
        payload = {'batchId': batch['id'], 'assignee': 'admin', 'generation': batch['generation'], 'previousAssignee': 'tech'}
        for actor in ('tech', 'lead', 'other'):
            with self.subTest(actor=actor), self.assertRaises(PermissionError):
                server.workflow_reassign_task(self.portal, payload, self.users[actor])
        with self.assertRaisesRegex(ValueError, 'workflow_task_not_found'):
            server.workflow_reassign_task(self.ozon, payload, self.users['admin'])
        with self.assertRaisesRegex(ValueError, 'workflow_assignee_required'):
            server.workflow_reassign_task(self.portal, {**payload, 'assignee': 'other'}, self.users['account'])
        with self.assertRaisesRegex(ValueError, 'workflow_version_conflict'):
            server.workflow_reassign_task(self.portal, {**payload, 'previousAssignee': 'lead'}, self.users['account'])
        with self.assertRaisesRegex(ValueError, 'workflow_version_conflict'):
            server.workflow_reassign_task(self.portal, {**payload, 'generation': 2}, self.users['account'])

        day = '2026-11-09'
        server.workflow_schedule_task(self.portal, {'batchId': batch['id'], 'day': day, 'minutes': 60, 'startTime': '10:00'}, self.users['tech'])
        server.workflow_schedule_task(self.ozon, {'batchId': busy['id'], 'day': day, 'minutes': 60, 'startTime': '10:30'}, self.users['admin'])
        with self.assertRaisesRegex(ValueError, 'workflow_reassign_calendar_conflict') as failure:
            server.workflow_reassign_task(self.portal, payload, self.users['account'])
        self.assertEqual(failure.exception.status, 409)
        self.assertEqual(failure.exception.details, {'day': day, 'reason': 'workflow_time_overlap'})
        detail = server.workflow_list(self.portal, self.users['tech'], batch['id'])['batch']
        self.assertEqual((detail['assignee'], detail['schedule'][0]['assignee']), ('tech', 'tech'))
        with server.connect_db() as db:
            self.assertIsNone(db.execute("SELECT id FROM workflow_events WHERE action='task_reassigned'").fetchone())

    def test_reassign_preserves_active_semantic_job_scope(self):
        self.plan()
        batch = self.batch()
        payload = {'batchId': batch['id'], 'assignee': 'admin'}
        with self.assertRaisesRegex(ValueError, 'workflow_reassign_busy'):
            server.workflow_reassign_task(self.portal, payload, self.users['account'])
        job = server.semantic_create_job(self.portal, CARD, '', self.users['account'], workflow_batch=batch['id'])
        with server.connect_db() as db:
            db.execute("UPDATE workflow_batches SET status='partial' WHERE id=?", (batch['id'],))
        with self.assertRaisesRegex(ValueError, 'workflow_reassign_busy'):
            server.workflow_reassign_task(self.portal, payload, self.users['account'])
        with server.connect_db() as db:
            db.execute("UPDATE semantic_jobs SET status='failed' WHERE id=?", (job['jobId'],))
            db.execute("UPDATE workflow_cards SET state='failed' WHERE batch_id=?", (batch['id'],))
        server.workflow_reassign_task(self.portal, payload, self.users['account'])
        detail = server.workflow_list(self.portal, self.users['admin'], batch['id'])['batch']
        self.assertEqual(detail['cards'][0]['job']['status'], 'failed')
        with server.connect_db() as db:
            self.assertEqual(db.execute('SELECT user_login FROM semantic_jobs WHERE id=?', (job['jobId'],)).fetchone()[0], 'account')

    def test_workflow_locator_returns_only_authorized_portal_and_hides_unknown_tasks(self):
        self.plan()
        batch = self.batch()
        path = '/api/content-workflow/locate'
        handler = object.__new__(server.OpticardsHandler)
        handler.path = path + '?batch_id=' + batch['id']
        with patch.object(handler, 'send_json') as send:
            with patch.object(handler, 'current_user', return_value=None):
                self.assertTrue(handler.handle_content_workflow(path, 'GET'))
                send.assert_called_once_with(401, {'error': 'unauthorized'})
            send.reset_mock()
            with patch.object(handler, 'current_user', return_value=self.users['tech']):
                self.assertTrue(handler.handle_content_workflow(path, 'GET'))
                send.assert_called_once_with(200, {'portalId': str(self.portal)})
            send.reset_mock()
            with patch.object(handler, 'current_user', return_value=self.users['other']):
                self.assertTrue(handler.handle_content_workflow(path, 'GET'))
                send.assert_called_once_with(404, {'error': 'workflow_task_not_found'})
            send.reset_mock()
            with patch.object(handler, 'current_user', return_value=self.users['admin']):
                handler.path = path + '?batch_id=missing'
                self.assertTrue(handler.handle_content_workflow(path, 'GET'))
                send.assert_called_once_with(404, {'error': 'workflow_task_not_found'})

    def test_semantic_workset_shows_saved_finals_to_assignee_and_admin(self):
        self.plan(self.portal)
        self.plan(self.ozon)
        wb = self.batch(portal=self.portal)
        ozon = self.batch(portal=self.ozon)
        with server.connect_db() as db:
            db.execute("UPDATE workflow_cards SET state='ready'")
            db.executemany('INSERT INTO card_drafts(portal_id,card_key,payload_json) VALUES(?,?,?)', [
                (self.portal, '1001', json.dumps({'meta': {'semanticCore': FINAL['semanticCore']}})),
                (self.other, '1001', json.dumps({'meta': {'semanticCoreFinal': FINAL}})),
            ])

        def check(portal, batch, expected):
            for login in ('tech', 'admin'):
                with self.subTest(portal=portal, login=login, has_final=expected):
                    user = self.users[login]
                    summary = next(b for b in server.workflow_list(portal, user)['batches'] if b['id'] == batch['id'])
                    detail = server.workflow_list(portal, user, batch['id'])['batch']
                    for view in (summary, detail):
                        card, = view['cards']
                        self.assertEqual(card['cardKey'], '1001')
                        self.assertIs(card['hasSemanticFinal'], expected)
                        self.assertFalse(card['reviewed'])

        server.save_ozon_semantic_draft(self.ozon, {'cardKey': '1001', 'selected': [SELECTED]}, self.users['admin'])
        check(self.ozon, ozon, False)
        check(self.portal, wb, False)
        server.save_ozon_semantic_draft(self.ozon, {
            'cardKey': '1001', 'selected': [SELECTED], 'final': [SELECTED], 'finalSelection': FINAL,
        }, self.users['admin'])
        check(self.ozon, ozon, True)
        check(self.portal, wb, False)
        with server.connect_db() as db:
            db.execute('UPDATE card_drafts SET payload_json=? WHERE portal_id=? AND card_key=?',
                       (json.dumps({'meta': {'semanticCoreFinal': FINAL}}), self.portal, '1001'))
        check(self.portal, wb, True)
        with self.assertRaisesRegex(ValueError, 'workflow_review_all_cards'):
            server.workflow_export_files(self.ozon, {'batchId': ozon['id']}, self.users['admin'])

    def test_delivery_history_explains_automatic_recipient_result_and_generation_without_payload_secrets(self):
        self.plan();batch=self.batch()
        with server.connect_db() as db:
            db.execute("INSERT INTO workflow_people(login,bitrix_id) VALUES('tech',91)")
            raw=dict(db.execute('SELECT * FROM workflow_batches WHERE id=?',(batch['id'],)).fetchone())
            server.workflow_notify(db,raw,49,77)
            db.execute("UPDATE workflow_outbox SET status='sent' WHERE portal_id=?",(self.portal,))
            db.execute("UPDATE workflow_batches SET generation=3 WHERE id=?",(batch['id'],))
        delivery=self.list()['deliveries'][0]
        self.assertTrue(delivery['automatic']);self.assertEqual(delivery['recipient'],'tech')
        self.assertEqual(delivery['recipientName'],'tech');self.assertEqual(delivery['bitrixUserId'],91)
        self.assertEqual((delivery['good'],delivery['total'],delivery['generation']),(49,77,1))
        self.assertTrue(delivery['previousGeneration']);self.assertEqual(delivery['batchTitle'],batch['title'])
        self.assertTrue(delivery['updated_at']);self.assertNotIn('payload_json',delivery)
        self.assertEqual(self.list(self.other,'other')['deliveries'],[])

    def test_mail_delivery_details_do_not_expose_body_credentials_or_client_address_to_tech(self):
        self.plan();batch=self.batch()
        data={'actor':'account','to':'client@example.invalid','subject':'Согласование',
              'body':'Private body','password':'secret-password','origin':'secret-webhook'}
        with server.connect_db() as db:
            db.execute("INSERT INTO workflow_outbox(id,portal_id,batch_id,kind,dedup_key,status,payload_json) VALUES('mail',?,?,'crm_email','mail-test','sent',?)",(self.portal,batch['id'],json.dumps(data)))
        delivery=self.list()['deliveries'][0]
        self.assertEqual(delivery['recipient'],'client@example.invalid');self.assertEqual(delivery['actorName'],'account')
        self.assertFalse(delivery['automatic']);self.assertEqual(delivery['subject'],'Согласование')
        for forbidden in ('body','password','origin','payload_json','dedup_key'):self.assertNotIn(forbidden,delivery)
        tech=self.list(user='tech')['deliveries'][0]
        for forbidden in ('recipient','subject','actor','actorName'):self.assertNotIn(forbidden,tech)

    def test_pdf_is_real_embedded_unicode_and_versioned(self):
        import font_roboto
        from reportlab.pdfbase.ttfonts import TTFont
        font=TTFont('test-roboto',str(Path(font_roboto.__file__).parent/'files/Roboto-Regular.ttf'))
        self.assertIn(ord('Я'),font.face.charToGlyph)
        plan=self.plan();file=server.workflow_export_plan(self.portal,plan,self.users['account'])
        self.assertEqual(file,server.workflow_export_plan(self.portal,plan,self.users['account']))
        self.assertTrue(self.file(file['fileId'])['body'].startswith(b'%PDF-'))

    def test_cross_client_day_limit_and_concurrent_reservations(self):
        self.plan();self.plan(self.other)
        first=self.batch('content');second=self.batch('content',self.other)
        barrier=threading.Barrier(2);results=[]
        def save(portal,batch,login):
            barrier.wait()
            try:server.workflow_schedule_task(portal,{'batchId':batch['id'],'day':'2026-11-09','minutes':300},self.users[login]);results.append('ok')
            except ValueError as e:results.append(str(e))
        threads=[threading.Thread(target=save,args=(self.portal,first,'account')),threading.Thread(target=save,args=(self.other,second,'other'))]
        for t in threads:t.start()
        for t in threads:t.join(15)
        self.assertEqual(sorted(results),['ok','workflow_day_overloaded'])
        calendar=server.workflow_calendar(self.users['tech'],'tech','2026-11-09','2026-11-15')
        self.assertEqual(calendar['days'][0]['used'],300)
        with self.assertRaisesRegex(ValueError,'nonworking_day'):
            server.workflow_schedule_task(self.portal,{'batchId':first['id'],'day':'2026-11-14','minutes':60},self.users['tech'])

    def test_semantic_workbook_preserves_demand_reasons_and_client_rejection(self):
        from openpyxl import load_workbook
        _,batch,file_id=self.reviewed_semantic()
        original=self.file(file_id)
        book=load_workbook(io.BytesIO(original['body']))
        sheet=book[book['_OptiCards'].cell(2,1).value]
        self.assertEqual(sheet['E2'].value,100)
        self.assertEqual(sheet.max_column,11)
        self.assertEqual(sheet['F2'].value,SELECTED['relevanceReason'])
        sheet['G2']='Нет'
        sheet['K2']='Уточнить состав'
        raw=io.BytesIO();book.save(raw)
        payload={'fileId':file_id,'body':base64.b64encode(raw.getvalue()).decode()}
        preview=server.workflow_approve_file(self.portal,payload,self.users['account'],True,True)
        self.assertEqual(preview['changeCount'],2)
        self.assertEqual(preview['changes'][-1]['after'],'Уточнить состав')
        result=server.workflow_approve_file(self.portal,{**payload,'previewHash':preview['hash']},self.users['account'],True)
        accepted=json.loads(self.file(result['fileId'])['snapshot_json'])
        self.assertEqual(accepted['cards']['1001']['final']['selected'],[])
        self.assertEqual(self.batch()['status'],'approved')
        with server.connect_db() as db:
            returned=db.execute('SELECT body FROM workflow_returns WHERE source_file_id=?',(file_id,)).fetchone()[0]
        self.assertEqual(returned,raw.getvalue())

    def test_selective_semantic_retry_preserves_ready_cards_and_open_review_generation(self):
        cards = [CARD, {**CARD, 'cardKey':'1002', 'nmID':'1002'}, {**CARD, 'cardKey':'1003', 'nmID':'1003'}]
        with server.connect_db() as db:
            db.execute('UPDATE portals SET cards_snapshot_json=? WHERE id=?',(json.dumps(cards),self.ozon))
        self.plan(self.ozon, cardKeys=['1001','1002','1003'])
        batch = self.batch(portal=self.ozon)
        actor = self.users['tech']
        jobs = [server.semantic_create_job(self.ozon,card,'спрей',self.users['account'],workflow_batch=batch['id']) for card in cards[1:]]
        with server.connect_db() as db:
            db.execute("UPDATE workflow_cards SET state='reviewed',final_json=? WHERE batch_id=? AND card_key='1001'",
                       (json.dumps(FINAL),batch['id']))
            for job, error in zip(jobs, ('semantic_source_unavailable','semantic_model_unavailable')):
                db.execute("UPDATE semantic_jobs SET status='failed',error=? WHERE id=?",(error,job['jobId']))
                db.execute("UPDATE workflow_cards SET state='failed',error=? WHERE job_id=? AND batch_id=?",
                           (error,job['jobId'],batch['id']))
            db.execute("UPDATE workflow_batches SET status='partial' WHERE id=?",(batch['id'],))
            before = [tuple(row) for row in db.execute("SELECT * FROM workflow_cards WHERE batch_id=? AND card_key IN ('1001','1003') ORDER BY card_key",(batch['id'],))]
        retry = {'batchId':batch['id'],'retryJobIds':[jobs[0]['jobId']]}
        with self.assertRaises(PermissionError):
            server.workflow_start_batch(self.ozon,retry,self.users['other'])
        self.assertEqual(server.workflow_start_batch(self.ozon,retry,actor),{'started':True,'queued':1})
        with server.connect_db() as db:
            state = db.execute('SELECT status,generation FROM workflow_batches WHERE id=?',(batch['id'],)).fetchone()
            self.assertEqual(tuple(state),('collecting',batch['generation']))
            self.assertEqual(before,[tuple(row) for row in db.execute("SELECT * FROM workflow_cards WHERE batch_id=? AND card_key IN ('1001','1003') ORDER BY card_key",(batch['id'],))])
        server.workflow_process_batch(batch['id'])
        with server.connect_db() as db:
            self.assertEqual([tuple(row) for row in db.execute('SELECT status,error FROM semantic_jobs WHERE id IN (?,?) ORDER BY card_key',
                tuple(job['jobId'] for job in jobs))],[('queued',''),('failed','semantic_model_unavailable')])

    def test_import_rejects_other_task_file_formulas_and_stale_manifest(self):
        from openpyxl import load_workbook
        _,_,file_id=self.reviewed_semantic()
        original=self.file(file_id)
        book=load_workbook(io.BytesIO(original['body']))
        book['_OptiCards']['A1']='other-file'
        raw=io.BytesIO();book.save(raw)
        with self.assertRaisesRegex(ValueError,'version_conflict'):
            server.workflow_approve_file(self.portal,{'fileId':file_id,'body':base64.b64encode(raw.getvalue()).decode()},self.users['account'],True,True)
        with self.assertRaises(PermissionError):server.workflow_approve_file(self.portal,{'fileId':file_id},self.users['tech'])

    def test_new_semantic_format_creates_version_and_preserves_previous_workbook(self):
        _,batch,file_id=self.reviewed_semantic()
        previous=self.file(file_id)
        with server.connect_db() as db:
            snapshot=json.loads(previous['snapshot_json']);snapshot['layoutVersion']=3
            db.execute('UPDATE workflow_files SET snapshot_json=? WHERE id=?',(json.dumps(snapshot),file_id))
        exported=server.workflow_export_files(self.portal,{'batchId':batch['id']},self.users['account'])
        self.assertNotEqual(exported['fileIds'],[file_id]);current=self.file(exported['fileIds'][0])
        self.assertEqual(current['version'],previous['version']+1)
        self.assertEqual(json.loads(current['snapshot_json'])['layoutVersion'],4)
        self.assertEqual(self.file(file_id)['body'],previous['body'])
        self.assertEqual(server.workflow_export_files(self.portal,{'batchId':batch['id']},self.users['account']),exported)

    def test_content_uses_frozen_agreed_semantic_and_independent_files(self):
        plan,_,file_id=self.reviewed_semantic()
        server.workflow_approve_file(self.portal,{'fileId':file_id},self.users['account'])
        self.approve_plan(plan)
        batch=self.batch('content')
        server.workflow_schedule_task(self.portal,{'batchId':batch['id'],'day':'2026-11-09','minutes':30},self.users['tech'])
        server.workflow_start_batch(self.portal,{'batchId':batch['id']},self.users['account'])
        server.workflow_process_batch(batch['id'])
        fake={'draftContent':{'title':{'value':'Название по принятому СЯ','reason':'Учтён поисковый запрос'},'description':{'value':'Описание по принятому СЯ','reason':'Указано применение'},'characteristics':{'shape':{'name':'Форма','value':['спрей']}}}}
        with patch.object(server,'build_card_content_reoptimization',return_value=fake) as model:
            server.workflow_process_batch(batch['id'])
        self.assertTrue(model.call_args.kwargs['frozen_semantic'])
        self.assertEqual(model.call_args.args[3][0]['query'],SELECTED['query'])
        card=server.workflow_list(self.portal,self.users['account'],batch['id'])['batch']['cards'][0]
        self.assertEqual(card['result']['characteristics'],[{'name':'Форма','value':'спрей'}])
        self.assertNotIn('_generationReasons',card['result'])
        comparison=server.workflow_content_comparison(self.portal,batch['id'],'1001',self.users['tech'])
        self.assertEqual(comparison['original']['title'],CARD['title'])
        self.assertEqual(comparison['original']['characteristics'][0]['value'],'спрей')
        self.assertEqual(comparison['reasons'],{'title':'Учтён поисковый запрос','description':'Указано применение'})
        with self.assertRaisesRegex(ValueError,'workflow_task_not_found'):
            server.workflow_content_comparison(self.ozon,batch['id'],'1001',self.users['tech'])
        card['result']['title']='Заголовок после ручной проверки'
        server.workflow_review_card(self.portal,{'batchId':batch['id'],'cardKey':'1001','content':card['result']},self.users['tech'])
        self.assertEqual(server.workflow_content_comparison(self.portal,batch['id'],'1001',self.users['tech'])['reasons'],{'description':'Указано применение'})
        files=server.workflow_export_files(self.portal,{'batchId':batch['id']},self.users['tech'])['fileIds']
        self.assertEqual([self.file(f)['kind'] for f in files],['title','description','characteristics'])
        for file_id in files:
            self.assertNotIn('_generationReasons',json.loads(self.file(file_id)['snapshot_json'])['cards']['1001']['content'])
        for file_id in files[:-1]:
            server.workflow_approve_file(self.portal,{'fileId':file_id},self.users['account'])
            self.assertNotEqual(self.batch('content')['status'],'approved')
        server.workflow_approve_file(self.portal,{'fileId':files[-1]},self.users['account'])
        self.assertEqual(self.batch('content')['status'],'approved')

    def test_ozon_batch_uses_same_task_approval_contract(self):
        _,batch,file_id=self.reviewed_semantic(self.ozon)
        server.workflow_approve_file(self.ozon,{'fileId':file_id},self.users['account'])
        self.assertEqual(self.batch(portal=self.ozon)['status'],'approved')

    def test_ozon_content_review_updates_the_card_draft_and_its_task_file(self):
        second={**CARD,'nmID':'1002','sku':'1002','cardKey':'1002','title':'Вторая карточка'}
        with server.connect_db() as db:
            db.execute('UPDATE portals SET cards_snapshot_json=? WHERE id=?',(json.dumps([CARD,second]),self.ozon))
        self.plan(self.ozon,cardKeys=['1001','1002'],tasks=[
            'semantic_core_collection','optimized_product_title','optimized_description','optimized_characteristics'])
        tasks={tuple(batch['fields']):batch for batch in self.list(self.ozon)['batches']}
        batch=tasks[('title',)]
        specialist=self.users['tech']
        initial=server.save_ozon_card_draft(self.ozon,{
            'cardKey':'1001','sku':'1001','title':CARD['title'],
            'content':{'title':'Старое локальное имя','description':'Описание редактора',
                       'characteristics':[{'name':'Цвет','value':'белый'}]},
            'approval':{'contentStatus':'approved'},
        },specialist)['draft']
        with server.connect_db() as db:
            db.execute("UPDATE workflow_batches SET status='review' WHERE id=?",(batch['id'],))
            db.execute("UPDATE workflow_cards SET state='generated',result_json=? WHERE batch_id=?",
                       (json.dumps({'title':'Предложенное имя'}),batch['id']))
        server.workflow_schedule_task(self.ozon,{'batchId':batch['id'],'day':'2026-11-09','minutes':30},specialist)
        work=server.workflow_content_comparison(self.ozon,batch['id'],'1001',specialist,include_work=True)['work']
        self.assertEqual(work['batch']['fields'],['title'])
        self.assertEqual(work['related'],{'description':'planned','characteristics':'planned'})
        self.assertEqual(work['card']['result'],{'title':'Предложенное имя'})
        payload={'batchId':batch['id'],'cardKey':'1001','generation':1,'reviewRevision':work['reviewRevision'],
                 'content':{'title':'Проверенное имя','description':'Эта правка вне задачи'}}
        with patch.object(server,'workflow_event',side_effect=RuntimeError('fixture rollback')):
            with self.assertRaisesRegex(RuntimeError,'fixture rollback'):
                server.workflow_review_card(self.ozon,payload,specialist)
        self.assertEqual(server.get_ozon_card_draft(self.ozon,'1001',specialist)['draft']['revision'],initial['revision'])
        self.assertEqual(server.workflow_content_comparison(self.ozon,batch['id'],'1001',specialist,include_work=True)['work']['card']['state'],
                         'generated')
        saved=server.workflow_review_card(self.ozon,payload,specialist)
        self.assertEqual(saved['nextCardKey'],'1002')
        draft=saved['ozonDraft']['draft']
        self.assertEqual(draft['content'],{**initial['draft']['content'],'title':'Проверенное имя'})
        self.assertEqual(draft['approval']['contentStatus'],'draft')
        self.assertEqual(list(draft['workflowReview']),['title'])
        self.assertEqual(draft['workflowReview']['title']['taskTitle'],batch['title'])
        self.assertEqual(draft['workflowReview']['title']['batchId'],batch['id'])
        with patch.object(server,'utc_now',return_value=server.utc_now()+server.dt.timedelta(hours=1)):
            repeated=server.workflow_review_card(self.ozon,payload,specialist)
        self.assertEqual(repeated['ozonDraft']['draft']['workflowReview'],draft['workflowReview'])
        self.assertEqual(server.get_ozon_card_draft(self.ozon,'1001',specialist)['draft']['draft'],draft)
        with self.assertRaisesRegex(ValueError,'ozon_card_draft_conflict'):
            server.save_ozon_card_draft(self.ozon,{**initial['draft'],'expectedRevision':initial['revision']},specialist)
        server.workflow_review_card(self.ozon,{'batchId':batch['id'],'cardKey':'1002','content':{'title':'Второе имя'}},specialist)
        [file_id]=server.workflow_export_files(self.ozon,{'batchId':batch['id']},specialist)['fileIds']
        self.assertEqual(self.file(file_id)['kind'],'title')
        cards=json.loads(self.file(file_id)['snapshot_json'])['cards']
        self.assertEqual(cards['1001']['content'],{'title':'Проверенное имя'})
        self.assertEqual(cards['1002']['content'],{'title':'Второе имя'})
        with server.connect_db() as db:
            db.execute("UPDATE workflow_batches SET status='generating',generation=2 WHERE id=?",(batch['id'],))
            db.execute("UPDATE workflow_cards SET state='generated' WHERE batch_id=? AND card_key='1001'",(batch['id'],))
            db.execute("UPDATE workflow_cards SET state='queued',result_json=NULL WHERE batch_id=? AND card_key='1002'",(batch['id'],))
        server.workflow_review_card(self.ozon,{'batchId':batch['id'],'cardKey':'1001','generation':2,'content':{'title':'Имя из новой версии'}},specialist)
        running=server.workflow_content_comparison(self.ozon,batch['id'],'1001',specialist,include_work=True)['work']
        self.assertEqual((running['batch']['status'],running['batch']['generation']),('generating',2))
        self.assertEqual(running['cards'][1]['state'],'queued')
        self.assertEqual(json.loads(self.file(file_id)['snapshot_json'])['cards'],cards)

    def test_ozon_reviews_merge_fields_and_detect_a_new_save_in_the_same_field(self):
        self.plan(self.ozon,tasks=['semantic_core_collection','optimized_product_title','optimized_description','optimized_characteristics'])
        tasks={tuple(batch['fields']):batch for batch in self.list(self.ozon)['batches']}
        specialist=self.users['tech']

        def ready(field,content):
            batch=tasks[(field,)]
            with server.connect_db() as db:
                db.execute("UPDATE workflow_batches SET status='review' WHERE id=?",(batch['id'],))
                db.execute("UPDATE workflow_cards SET state='generated',result_json=? WHERE batch_id=?",(json.dumps(content),batch['id']))
            server.workflow_schedule_task(self.ozon,{'batchId':batch['id'],'day':'2026-11-09','minutes':30},specialist)
            view=server.workflow_content_comparison(self.ozon,batch['id'],'1001',specialist,include_work=True)['work']
            return {'batchId':batch['id'],'cardKey':'1001','reviewRevision':view['reviewRevision'],'content':content}

        title=ready('title',{'title':'Проверенный заголовок'})
        description=ready('description',{'description':'Проверенное описание'})
        desc=server.workflow_review_card(self.ozon,description,specialist)['ozonDraft']
        both=server.workflow_review_card(self.ozon,title,specialist)['ozonDraft']
        self.assertEqual(both['draft']['content']['description'],'Проверенное описание')
        self.assertEqual(both['draft']['workflowReview']['description'],desc['draft']['workflowReview']['description'])
        self.assertEqual(set(both['draft']['workflowReview']),{'title','description'})
        server.build_ozon_card_audit(self.ozon,{'card':CARD},specialist)
        stored=server.get_ozon_card_draft(self.ozon,'1001',specialist)['draft']
        self.assertEqual(stored['draft']['content'],both['draft']['content'])

        # Updating one field directly clears its old review mark and leaves the others.
        manual={**stored['draft'],'expectedRevision':stored['revision'],
                'content':{**stored['draft']['content'],'title':'Новое ручное имя'}}
        result=server.save_ozon_card_draft(self.ozon,manual,specialist)['draft']['draft']
        self.assertEqual(set(result['workflowReview']),{'description'})
        with self.assertRaisesRegex(ValueError,'workflow_content_review_conflict'):
            server.workflow_review_card(self.ozon,title,specialist)
        view=server.workflow_content_comparison(self.ozon,title['batchId'],'1001',specialist,include_work=True)['work']
        self.assertEqual(view['card']['result'],{'title':'Проверенный заголовок'})
        changes=ready('characteristics',{'characteristics':[{'name':'Цвет','value':'белый'}]})
        saved=server.workflow_review_card(self.ozon,changes,specialist)['ozonDraft']['draft']
        self.assertEqual({row['name']:row['value'] for row in saved['content']['characteristics']},
                         {'Форма':'спрей','Цвет':'белый'})
        self.assertEqual(saved['content']['title'],'Новое ручное имя')
        self.assertEqual(set(saved['workflowReview']),{'description','characteristics'})

    def test_saved_semantic_starts_content_and_semantic_xlsx_can_be_exported_later(self):
        for portal, operator in [(self.portal, 'tech'), (self.ozon, 'admin')]:
            with self.subTest(portal=portal, operator=operator):
                plan,parent,_=self.reviewed_semantic(portal,review=False)
                self.approve_plan(plan,portal)
                task=self.batch('content',portal)
                start={'batchId':task['id'],'useSavedSemantic':True}
                server.workflow_start_batch(portal,{'batchId':task['id']},self.users[operator])
                self.assertEqual(self.batch('content',portal)['status'],'awaiting_semantic')
                server.workflow_start_batch(portal,start,self.users[operator])
                before=self.batch(portal=portal)
                self.assertFalse(before['cards'][0]['reviewed'])
                self.assertTrue(self.batch('content',portal)['usesInternalSemantic'])
                with server.connect_db() as db:
                    self.assertFalse(db.execute('SELECT 1 FROM workflow_files WHERE batch_id=?',(parent['id'],)).fetchone())
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM workflow_outbox WHERE batch_id IN (?,?)',(parent['id'],task['id'])).fetchone()[0],0)
                fake={'draftContent':{'title':'Наименование','description':'Описание','characteristics':[]}}
                builder='build_ozon_card_content_reoptimization_result' if portal==self.ozon else 'build_card_content_reoptimization'
                with patch.object(server,builder,return_value=fake) as model:
                    server.workflow_process_batch(task['id'])
                selected=model.call_args.args[1]['selected'] if portal==self.ozon else model.call_args.args[3]
                self.assertEqual(selected[0]['query'],SELECTED['query'])
                comparison=server.workflow_content_comparison(portal,task['id'],'1001',self.users['tech'])
                self.assertEqual(comparison['original']['title'],CARD['title'])
                self.assertEqual(comparison['reasons'],{})
                server.workflow_review_card(portal,{'batchId':parent['id'],'cardKey':'1001'},self.users['tech'])
                files=server.workflow_export_files(portal,{'batchId':parent['id']},self.users['tech'])['fileIds']
                exported=self.file(files[0])
                self.assertEqual(exported['status'],'review')
                self.assertEqual(json.loads(exported['snapshot_json'])['cards']['1001']['final']['selected'][0]['query'],SELECTED['query'])

    def test_new_description_version_uses_only_description_prompt_and_keeps_review_flow(self):
        for portal in (self.portal, self.ozon):
            with self.subTest(portal=portal):
                _,parent,_ = self.reviewed_semantic(portal,review=False)
                user = self.users['tech']
                task = server.workflow_content_task(portal,{
                    'parentId':parent['id'],'requestId':'description-repeat','fields':['description'],
                },user)['batchId']
                server.workflow_start_batch(portal,{'batchId':task,'useSavedSemantic':True},user)
                with server.connect_db() as db:
                    db.execute("UPDATE workflow_batches SET status='partial' WHERE id=?",(task,))
                    db.execute("UPDATE workflow_cards SET state='generated',result_json=? WHERE batch_id=?",
                               (json.dumps({'description':'Прежнее предложение'}),task))

                server.workflow_start_batch(portal,{'batchId':task,'action':'regenerate'},user)
                sentence = 'Спрей — средство от моли для защиты одежды при хранении. '
                expected = (sentence * (41 if portal == self.ozon else 33)).strip()

                def completion(description):
                    content = {'description':{'value':description,'reason':'Уточнено назначение'},
                               'title':{'value':'Другой заголовок'}}
                    return {'choices':[{'message':{'content':json.dumps(content)}}]},'fixture','openai'

                with patch.object(server,'content_reoptimization_completion',
                                  side_effect=[completion(CARD['description']),completion(expected)]) as model:
                    server.workflow_process_batch(task)
                self.assertEqual(model.call_count,2)
                messages = model.call_args_list[0].args[0]
                self.assertIn('Перепиши исходное описание',messages[0]['content'])
                style = server.OZON_CONTENT_TASK_DESCRIPTION_STYLE.strip()
                self.assertEqual(style in messages[0]['content'], portal == self.ozon)
                self.assertNotIn('Подготовь название',messages[0]['content'])
                self.assertNotIn('Подготовь характеристики',messages[0]['content'])
                evidence = json.loads(messages[1]['content'])['evidenceBundle']
                self.assertEqual(evidence['card']['description'],CARD['description'])
                self.assertEqual(evidence['semanticCore']['selectedKeywords'][0]['query'],SELECTED['query'])
                self.assertNotIn('titleMaxChars',evidence['constraints'])

                batch = server.workflow_list(portal,user,task)['batch']
                comparison = server.workflow_content_comparison(portal,task,'1001',user)
                self.assertEqual((batch['generation'],batch['fields']),(2,['description']))
                self.assertEqual(batch['cards'][0]['result'],{'description':expected})
                self.assertEqual(comparison['original'],{'description':CARD['description']})
                self.assertIn(SELECTED['query'],comparison['reasons']['description'])
                server.workflow_schedule_task(portal,{'batchId':task,'day':'2026-11-09','minutes':30},user)
                server.workflow_review_card(portal,{'batchId':task,'cardKey':'1001','generation':2,
                                                  'content':{'description':expected}},user)
                self.assertEqual(server.workflow_list(portal,user,task)['batch']['cards'][0]['state'],'reviewed')

    def test_ozon_description_rewrite_uses_editor_text_and_frozen_facts_without_saving(self):
        portal = self.ozon
        user = self.users['tech']
        _,parent,_ = self.reviewed_semantic(portal,review=False)
        task = server.workflow_content_task(portal,{
            'parentId':parent['id'],'requestId':'description-editor','fields':['description'],
        },user)['batchId']
        server.workflow_start_batch(portal,{'batchId':task,'useSavedSemantic':True},user)
        saved = 'Спрей защищает одежду при хранении.'
        with server.connect_db() as db:
            db.execute("UPDATE workflow_batches SET status='review' WHERE id=?",(task,))
            db.execute("UPDATE workflow_cards SET state='generated',result_json=? WHERE batch_id=?",
                       (json.dumps({'description':saved}),task))
            db.execute('UPDATE ozon_semantic_drafts SET payload_json=? WHERE portal_id=?',
                       (json.dumps({'final':[{'query':'новый несогласованный запрос'}]}),portal))
        server.workflow_schedule_task(portal,{'batchId':task,'day':'2026-11-09','minutes':30},user)
        comparison = server.workflow_content_comparison(portal,task,'1001',user,include_work=True)
        payload = {'batchId':task,'cardKey':'1001','generation':1,'reviewRevision':comparison['work']['reviewRevision'],
                   'currentText':saved+' Ручная правка.','instruction':'Уточни, от чего защищает спрей.'}
        proposed = 'Средство от моли защищает одежду при хранении.'

        def completion(text):
            body = {'description':{'value':text,'reason':'Уточнено назначение.'},'title':{'value':'Подмена'}}
            return {'choices':[{'message':{'content':json.dumps(body)}}]},'fixture','openai'

        with patch.object(server,'content_reoptimization_completion',
                          return_value=completion(proposed+'\n\nВес упаковки: 200 г.')) as model:
            padded = {**payload,'currentText':payload['currentText']+' '*6500,
                      'instruction':' '*2100+payload['instruction']}
            result = server.workflow_rewrite_ozon_description(portal,padded,user)
            with self.assertRaises(PermissionError):
                server.workflow_rewrite_ozon_description(portal,payload,self.users['lead'])
            with self.assertRaisesRegex(ValueError,'workflow_version_conflict'):
                server.workflow_rewrite_ozon_description(portal,{**payload,'generation':2},user)
            model.assert_called_once()
            request = model.call_args.args[0]
            self.assertIn(server.OZON_CONTENT_TASK_DESCRIPTION_STYLE,request[0]['content'])
            evidence = json.loads(request[1]['content'])
            self.assertEqual(evidence['approvedKeywords'],[SELECTED['query']])
            self.assertEqual(evidence['draftToEdit'],payload['currentText'])
            self.assertEqual(evidence['editorInstruction'],payload['instruction'])
            self.assertEqual(evidence['cardFacts']['description'],CARD['description'])
        self.assertEqual(result,{'description':proposed,'explanation':'Уточнено назначение.'})
        self.assertEqual(server.workflow_content_comparison(portal,task,'1001',user,include_work=True),comparison)
        with server.connect_db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM ozon_card_drafts WHERE portal_id=?',(portal,)).fetchone()[0],0)
        for reply,code in ((completion(payload['currentText']),'workflow_description_unchanged'),
                           (completion('Вес упаковки: 200 г.'),'workflow_description_rejected'),
                           (completion('Ключевые слова: средство от моли.'),'workflow_description_rejected')):
            with patch.object(server,'content_reoptimization_completion',return_value=reply):
                with self.assertRaisesRegex(ValueError,code):
                    server.workflow_rewrite_ozon_description(portal,payload,user)
        with patch.object(server,'content_reoptimization_completion',side_effect=TimeoutError()):
            with self.assertRaisesRegex(ValueError,'workflow_model_unavailable'):
                server.workflow_rewrite_ozon_description(portal,payload,user)

        def concurrent_review(messages):
            server.workflow_review_card(portal,{**payload,'content':{'description':'Другая ручная редактура.'}},user)
            return completion(proposed)

        with patch.object(server,'content_reoptimization_completion',side_effect=concurrent_review):
            with self.assertRaisesRegex(ValueError,'workflow_content_review_conflict'):
                server.workflow_rewrite_ozon_description(portal,payload,user)

    def test_ozon_description_failure_can_retry_one_card_and_save_manual_review(self):
        portal = self.ozon
        user = self.users['tech']
        keys = ['1001','1002','1003']
        cards = [{**CARD,'cardKey':key,'nmID':key,'sku':key} for key in keys]
        semantics = {'final':[SELECTED],'finalSelection':{'current':[],'selected':[SELECTED],'removal':[]}}
        with server.connect_db() as db:
            db.execute('UPDATE portals SET cards_snapshot_json=? WHERE id=?',(json.dumps(cards),portal))
            db.executemany('INSERT INTO ozon_semantic_drafts(portal_id,card_key,payload_json) VALUES(?,?,?)',
                           [(portal,key,json.dumps({'cardKey':key,**semantics})) for key in keys])
        self.plan(portal,cardKeys=keys,tasks=['semantic_core_collection','optimized_description'])
        task = self.batch('content',portal)['id']
        server.workflow_schedule_task(portal,{'batchId':task,'day':'2026-11-09','minutes':30},user)
        server.workflow_start_batch(portal,{'batchId':task,'useSavedSemantic':True},user)
        ready = {'draftContent':{'description':'Готовое описание.'}}
        rejected = server.ContentTaskDescriptionError(20,[2250,2500],[{'cleanChars':0}])
        with patch.object(server,'build_ozon_content_task_result',side_effect=[TimeoutError(),rejected,ready]):
            for _ in range(4):
                server.workflow_process_batch(task)
        detail = server.workflow_list(portal,user,task)['batch']
        self.assertEqual(detail['status'],'partial')
        self.assertEqual([card['error'] for card in detail['cards']],
                         ['workflow_model_unavailable','workflow_description_rejected',''])
        response = server.workflow_content_comparison(portal,task,'1002',user,include_work=True)
        self.assertEqual(response['original']['description'],CARD['description'])
        self.assertIsNone(response['work']['card']['result'])
        retry = {'batchId':task,'cardKey':'1001','generation':detail['generation']}
        self.assertEqual(server.workflow_retry_failed_ozon_description(portal,retry,user),{'started':True,'queued':1})
        with self.assertRaisesRegex(ValueError,'workflow_card_not_ready'):
            server.workflow_retry_failed_ozon_description(portal,retry,user)
        during_retry = server.workflow_list(portal,user,task)['batch']
        self.assertEqual([card['state'] for card in during_retry['cards']],['queued','failed','generated'])
        manual = {**retry,'cardKey':'1002','content':{'description':'Описание, проверенное специалистом.'}}
        with self.assertRaisesRegex(ValueError,'workflow_content_review_conflict'):
            server.workflow_review_card(portal,manual,user)
        manual['reviewRevision'] = response['work']['reviewRevision']
        self.assertEqual(server.workflow_review_card(portal,manual,user)['nextCardKey'],'1003')
        with patch.object(server,'build_ozon_content_task_result',return_value=ready) as generate:
            server.workflow_process_batch(task)
            server.workflow_process_batch(task)
            generate.assert_called_once()
        final = server.workflow_list(portal,user,task)['batch']
        self.assertEqual((final['status'],final['generation']),('review',detail['generation']))
        self.assertEqual([card['state'] for card in final['cards']],['generated','reviewed','generated'])
        self.assertEqual(final['cards'][1]['result'],manual['content'])
        self.assertEqual(final['cards'][2],detail['cards'][2])
        self.assertEqual(final['cards'][1]['error'],'')

    def test_ozon_title_template_uses_only_unambiguous_clothing_facts(self):
        attributes = [
            {'id':8229,'name':'Тип','value':['Легинсы']},
            {'id':31,'name':'Ozon #31','value':['Amaressence']},
            {'id':85,'name':'Бренд','value':['Другой бренд']},
            {'name':'Название модели (для объединения в одну карточку)','value':['Не часть заголовка']},
        ]
        raw = {
            'attributes': {'attributes': [
                {'id':90240,'values':[{'value':'Active, Fit'}]},
                {'id':90241,'values':[{'value':'Air'}]},
            ]},
            'attributeDefinitions': [
                {'id':90240,'name':'Серия в одежде и обуви'},
                {'id':90241,'name':'Название модели для шаблонизатора'},
            ],
        }
        card = {'title':'Эту строку нельзя разбирать','category':'Одежда','typeId':90242,
                'characteristics':attributes,'rawFields':raw}
        expected = {'type':'Легинсы','brand':'Amaressence','series':'Active, Fit','model':'Air'}
        def fields(snapshot):
            result = server.workflow_ozon_title_template(snapshot)
            return {field['key']:field['value'] for field in result['fields']}
        self.assertEqual(fields(card),expected)
        self.assertEqual(fields({**card,'typeName':'Брюки'}),{**expected,'type':''})
        conflicting = {**card,'characteristics':[*attributes,{'name':'Бренд в одежде и обуви','value':['Другой']}]}
        self.assertEqual(fields(conflicting),{**expected,'brand':''})
        partial = {**card,'rawFields':{},'characteristics':[attributes[1],attributes[-1]]}
        self.assertEqual(fields(partial),{'type':'','brand':'Amaressence','series':'','model':''})
        self.assertEqual(fields({**partial,'typeName':'Легинсы'})['type'],'Легинсы')
        self.assertIsNone(server.workflow_ozon_title_template({**card,'categoryPath':['Одежда','Спецодежда']}))
        self.assertIsNone(server.workflow_ozon_title_template({**card,'characteristics':[
            {'id':8229,'name':'Тип','value':['Легинсы рабочие']},attributes[1]]}))
        self.assertIsNone(server.workflow_ozon_title_template({**partial,'characteristics':[attributes[2]]}))

    def test_failed_ozon_title_review_uses_frozen_facts_and_advances_to_failed_or_generated_cards(self):
        portal = self.ozon
        specialist = self.users['tech']
        keys = ['1001','1002','1003']
        characteristics = [
            {'id':8229,'name':'Тип','value':['Легинсы']},
            {'id':31,'name':'Бренд в одежде и обуви','value':['Amaressence']},
            {'name':'Серия в одежде и обуви','value':['Active']},
            {'name':'Название модели для шаблонизатора','value':['Air']},
        ]
        cards = [{**CARD,'cardKey':key,'nmID':key,'sku':key,'title':'Имя из снимка','characteristics':characteristics}
                 for key in keys]
        with server.connect_db() as db:
            db.execute('UPDATE portals SET cards_snapshot_json=? WHERE id=?',(json.dumps(cards),portal))
        self.plan(portal,cardKeys=keys,tasks=['optimized_product_title'])
        batch = self.batch('content',portal)['id']
        old_content = {'title':'Ранее сохранённое имя','description':'Текст редактора',
                       'characteristics':[{'name':'Цвет','value':'чёрный'}]}
        old_draft = server.save_ozon_card_draft(portal,{'cardKey':'1001','sku':'1001','content':old_content},
                                               specialist)['draft']['draft']
        with server.connect_db() as db:
            db.execute('UPDATE portals SET cards_snapshot_json=? WHERE id=?',
                       (json.dumps([{**card,'title':'Другое имя','characteristics':[]} for card in cards]),portal))
            db.execute("UPDATE workflow_batches SET status='partial',generation=2 WHERE id=?",(batch,))
            db.execute("UPDATE workflow_cards SET state='failed',error='workflow_model_unavailable' WHERE batch_id=?",(batch,))
            db.execute("UPDATE workflow_cards SET state='generated',error='',result_json=? WHERE batch_id=? AND card_key='1003'",
                       (json.dumps({'title':'Готовое название'}),batch))
            sessions = {login: server.create_session(db,self.users[login]['id']) for login in ('tech','other')}

        def request(path, *, login='tech', payload=None):
            data = json.dumps(payload).encode() if payload is not None else b''
            method = 'POST' if payload is not None else 'GET'
            handler = object.__new__(server.OpticardsHandler)
            handler.client_address = ('127.0.0.1',0)
            handler.rfile = io.BytesIO((f'{method} {path} HTTP/1.1\r\n'
                                       f'Cookie: {server.SESSION_COOKIE}={sessions[login]}\r\n'
                                       f'Content-Length: {len(data)}\r\n\r\n').encode()+data)
            handler.wfile = io.BytesIO()
            handler.handle_one_request()
            headers, body = handler.wfile.getvalue().split(b'\r\n\r\n',1)
            return int(headers.split()[1]),json.loads(body)

        comparison = f'/api/content-workflow/comparison?portal_id={portal}&batch_id={batch}&card_key=1001'
        def review(**updates):
            return request('/api/content-workflow',payload={**manual,**updates})

        with patch.object(server,'ozon_request_json',side_effect=AssertionError('unexpected Ozon call')):
            denied,_ = request(comparison+'&work=1',login='other')
            self.assertEqual(denied,403)
            self.assertEqual(request(comparison)[0],404)
            status, details = request(comparison+'&work=1')
            self.assertEqual(status,200)
            self.assertEqual(details['original'],{'title':'Имя из снимка'})
            self.assertEqual(details['titleTemplate']['fields'],[
                {'key':'type','value':'Легинсы'}, {'key':'brand','value':'Amaressence'},
                {'key':'series','value':'Active'}, {'key':'model','value':'Air'},
            ])
            self.assertIsNone(details['work']['card']['result'])
            self.assertEqual(server.get_ozon_card_draft(portal,'1001',specialist)['draft']['draft'],old_draft)

            manual = {'action':'review_card','portalId':portal,'batchId':batch,'cardKey':'1001','generation':2,
                      'reviewRevision':details['work']['reviewRevision'],
                      'content':{'title':'Легинсы Amaressence Active Air'}}
            self.assertEqual(review()[1]['error'],'workflow_schedule_required')
            server.workflow_schedule_task(portal,{'batchId':batch,'day':'2026-11-09','minutes':30},specialist)
            self.assertEqual(review(generation=1)[1]['error'],'workflow_version_conflict')
            self.assertEqual(review(generation='2')[1]['error'],'workflow_content_review_conflict')
            self.assertEqual(review(reviewRevision=None)[1]['error'],'workflow_content_review_conflict')
            self.assertEqual(review(reviewRevision='another-revision')[1]['error'],'workflow_content_review_conflict')
            status, saved = review()
            self.assertEqual(status,200)
            self.assertEqual(saved['nextCardKey'],'1002')
            self.assertEqual(saved['ozonDraft']['draft']['content'],
                             {**old_draft['content'],'title':manual['content']['title']})
            self.assertEqual(server.workflow_list(portal,specialist,batch)['batch']['status'],'partial')

            _,second = request(comparison.replace('card_key=1001','card_key=1002')+'&work=1')
            status, saved = review(cardKey='1002',reviewRevision=second['work']['reviewRevision'],
                                   content={'title':'Вторая ручная правка'})
            self.assertEqual(status,200)
            self.assertEqual(saved['nextCardKey'],'1003')

        final = server.workflow_list(portal,specialist,batch)['batch']
        self.assertEqual(final['status'],'review')
        self.assertEqual([card['state'] for card in final['cards']],['reviewed','reviewed','generated'])
        self.assertEqual(final['cards'][2]['result'],{'title':'Готовое название'})
        with server.connect_db() as db:
            frozen = db.execute('SELECT snapshot_json FROM workflow_cards WHERE batch_id=? ORDER BY position',(batch,))
            self.assertEqual([json.loads(row[0]) for row in frozen],cards)

    def test_selective_description_retry_versions_only_matching_outputs(self):
        portal = self.ozon
        actor = self.users['tech']
        keys = ['1001', '1002', '1003']
        cards = [{**CARD, 'cardKey': key, 'nmID': key, 'sku': key} for key in keys]
        proposals = {'1001': 'Первый текст.\n\nSEO-ключи: средство от моли.',
                     '1002': 'Проверенный текст без списка.',
                     '1003': 'Третий текст.\n\nSEO-ключи: спрей от моли.'}
        semantics = {'final': [SELECTED], 'finalSelection': {'current': [], 'selected': [SELECTED], 'removal': []}}
        with server.connect_db() as db:
            db.execute('UPDATE portals SET cards_snapshot_json=? WHERE id=?', (json.dumps(cards), portal))
            db.executemany('INSERT INTO ozon_semantic_drafts(portal_id,card_key,payload_json) VALUES(?,?,?)',
                           [(portal, key, json.dumps({'cardKey': key, **semantics})) for key in keys])
        self.plan(portal, cardKeys=keys, tasks=['semantic_core_collection', 'optimized_description'])
        batch = self.batch('content', portal)
        batch_id = batch['id']
        server.workflow_start_batch(portal, {'batchId': batch_id, 'useSavedSemantic': True}, actor)
        with server.connect_db() as db:
            db.execute("UPDATE workflow_batches SET status='review' WHERE id=?", (batch_id,))
            db.executemany("UPDATE workflow_cards SET state='generated',result_json=? WHERE batch_id=? AND card_key=?",
                           [(json.dumps({'description': proposals[key]}), batch_id, key) for key in keys])
        server.workflow_schedule_task(portal, {'batchId': batch_id, 'day': '2026-11-09', 'minutes': 30}, actor)
        for key in keys[1:]:
            server.workflow_review_card(portal, {'batchId': batch_id, 'cardKey': key,
                                                  'content': {'description': proposals[key]}}, actor)

        def retained_state(db):
            untouched = db.execute("SELECT * FROM workflow_cards WHERE batch_id=? AND card_key='1002'", (batch_id,)).fetchone()
            drafts = db.execute('SELECT * FROM ozon_card_drafts WHERE portal_id=? ORDER BY card_key', (portal,)).fetchall()
            frozen = db.execute('SELECT * FROM workflow_content_semantics WHERE batch_id=? ORDER BY card_key', (batch_id,)).fetchall()
            return tuple(untouched), list(map(tuple, drafts)), list(map(tuple, frozen))

        with server.connect_db() as db:
            original = server.workflow_batch(db, portal, batch_id, actor, write=True)
            snapshots = {key: {'card': card, 'content': {'description': proposals[key]}}
                         for key, card in zip(keys, cards)}
            file_id = server.workflow_make_file(db, original, 'description', snapshots, actor)
            retained = retained_state(db)
        old_file = self.file(file_id)
        selected = {key: hashlib.sha256(proposals[key].encode('utf-8')).hexdigest() for key in ('1001', '1003')}
        retry = {'action': 'start', 'batchId': batch_id, 'generation': batch['generation'], 'retryDescriptionCards': selected}
        with self.assertRaises(PermissionError):
            server.workflow_start_batch(portal, retry, self.users['other'])
        with self.assertRaisesRegex(ValueError, 'workflow_version_conflict'):
            server.workflow_start_batch(portal, {**retry, 'retryDescriptionCards': {**selected, '1003': '0' * 64}}, actor)
        with server.connect_db() as db:
            self.assertEqual([row['state'] for row in db.execute('SELECT state FROM workflow_cards WHERE batch_id=? ORDER BY position',
                                                                 (batch_id,))], ['generated', 'reviewed', 'reviewed'])
        self.assertEqual(server.workflow_start_batch(portal, retry, actor),
                         {'started': True, 'queued': 2, 'generation': batch['generation'] + 1})
        with self.assertRaisesRegex(ValueError, 'workflow_version_conflict'):
            server.workflow_approve_file(portal, {'fileId': file_id}, self.users['account'])
        with self.assertRaisesRegex(ValueError, 'workflow_version_conflict'):
            server.workflow_start_batch(portal, retry, actor)
        ready = {'draftContent': {'description': 'Обновлённый текст.'}}
        with patch.object(server, 'build_ozon_content_task_result', return_value=ready) as generate:
            for _ in range(3):
                server.workflow_process_batch(batch_id)
        self.assertEqual([str(call.args[0]['sku']) for call in generate.call_args_list], ['1001', '1003'])
        self.assertEqual([call.args[4] for call in generate.call_args_list], [['description'], ['description']])
        with server.connect_db() as db:
            self.assertEqual(retained_state(db), retained)
        detail = server.workflow_list(portal, actor, batch_id)['batch']
        self.assertEqual(detail['status'], 'review')
        self.assertEqual([card['state'] for card in detail['cards']], ['generated', 'reviewed', 'generated'])
        self.assertEqual([card['result']['description'] for card in detail['cards']],
                         ['Обновлённый текст.', proposals['1002'], 'Обновлённый текст.'])
        self.assertFalse(detail['files'][0]['current'])
        self.assertEqual(self.file(file_id), old_file)

    def test_saved_semantic_survives_retry_after_source_changes(self):
        self.reviewed_semantic(review=False)
        task=self.batch('content')
        with self.assertRaisesRegex(ValueError,'workflow_plan_approval_required'):
            server.workflow_start_batch(self.portal,{'batchId':task['id']},self.users['tech'])
        server.workflow_start_batch(self.portal,{'batchId':task['id'],'useSavedSemantic':True},self.users['tech'])
        with patch.object(server,'build_card_content_reoptimization',side_effect=RuntimeError('fixture unavailable')):
            server.workflow_process_batch(task['id'])
        server.workflow_process_batch(task['id'])
        self.assertEqual(self.batch('content')['status'],'partial')
        with server.connect_db() as db:
            db.execute('DELETE FROM card_drafts WHERE portal_id=? AND card_key=?',(self.portal,'1001'))
        server.workflow_start_batch(self.portal,{'batchId':task['id']},self.users['tech'])
        fake={'draftContent':{'title':'Наименование','description':'Описание','characteristics':[]}}
        with patch.object(server,'build_card_content_reoptimization',return_value=fake) as model:
            server.workflow_process_batch(task['id'])
        self.assertEqual(model.call_args.args[3][0]['query'],SELECTED['query'])
        self.assertEqual(self.list()['plans'][0]['status'],'draft')

    def test_saved_semantic_is_required_for_every_card_and_task_is_scoped(self):
        plan=self.plan()
        self.approve_plan(plan)
        parent=self.batch()
        with self.assertRaises(PermissionError):
            server.workflow_content_task(self.portal,{'parentId':parent['id'],'requestId':'extra','assignee':'admin'},self.users['tech'])
        task=server.workflow_content_task(self.portal,{'parentId':parent['id'],'requestId':'extra'},self.users['tech'])
        with self.assertRaisesRegex(ValueError,'workflow_task_not_found'):
            server.workflow_start_batch(self.ozon,{'batchId':task['batchId'],'useSavedSemantic':True},self.users['tech'])
        with self.assertRaisesRegex(ValueError,'semantic_final_missing'):
            server.workflow_start_batch(self.portal,{'batchId':task['batchId'],'useSavedSemantic':True},self.users['tech'])
        detail=server.workflow_list(self.portal,self.users['tech'],task['batchId'])['batch']
        self.assertEqual(detail['status'],'planned')
        self.assertFalse(detail['semanticSourceLocked'])

    def test_legacy_semantic_review_fetches_only_rankings_outside_transaction_and_freezes_them(self):
        self.plan(self.ozon);batch=self.batch(portal=self.ozon)
        period={'d1':'2026-10-18','d2':'2026-11-16'}
        draft={'cardKey':'1001','final':[SELECTED],'finalSelection':{'current':[],'selected':[SELECTED],'removal':[],'period':period}}
        with server.connect_db() as db:
            db.execute("UPDATE workflow_cards SET state='ready' WHERE batch_id=?",(batch['id'],))
            db.execute('INSERT INTO ozon_semantic_drafts(portal_id,card_key,payload_json) VALUES(?,?,?)',(self.ozon,'1001',json.dumps(draft)))
        server.workflow_schedule_task(self.ozon,{'batchId':batch['id'],'day':'2026-11-09','minutes':30},self.users['tech'])
        def ranks(card,**kwargs):
            self.assertEqual(kwargs['period'],period);self.assertEqual(kwargs['marketplace'],'Ozon')
            # A second writer can acquire the database: no network under the review transaction.
            with server.connect_db() as db:db.execute('BEGIN IMMEDIATE');db.rollback()
            return {'source':'mpstats','period':period,'keywords':[{'query':'ранжируется','avgPos':8.5}]}
        for status, code in [(429,'semantic_source_rate_limited'), (422,'semantic_source_request_rejected')]:
            with self.subTest(http_status=status), patch.object(server,'fetch_mpstats_keywords_core',side_effect=server.MpstatsApiError(status,'private provider message')):
                with self.assertRaisesRegex(ValueError,'^'+code+'$'):
                    server.workflow_review_card(self.ozon,{'batchId':batch['id'],'cardKey':'1001'},self.users['tech'])
        with server.connect_db() as db:self.assertIsNone(db.execute('SELECT final_json FROM workflow_cards WHERE batch_id=?',(batch['id'],)).fetchone()[0])
        with patch.object(server,'fetch_mpstats_keywords_core',side_effect=ranks) as source,patch.object(server,'semantic_classify_query_batch') as classifier:
            for _ in range(2):server.workflow_review_card(self.ozon,{'batchId':batch['id'],'cardKey':'1001'},self.users['tech'])
        source.assert_called_once();classifier.assert_not_called()
        with server.connect_db() as db:final=json.loads(db.execute('SELECT final_json FROM workflow_cards WHERE batch_id=?',(batch['id'],)).fetchone()[0])
        self.assertEqual(final['selected'],[SELECTED]);self.assertEqual(final['semanticCore']['rankedKeywords'][0]['avgPos'],8.5)

    def test_mail_is_explicit_idempotent_and_unknown_delivery_is_not_repeated(self):
        _,_,file_id=self.reviewed_semantic()
        config={'action':'smtp','host':'smtp.example.invalid','port':465,'tls':'ssl','login':'service','password':'fixture-password','from':'service@example.invalid'}
        public=server.workflow_settings(self.users['admin'],config)
        self.assertNotIn('fixture-password',json.dumps(public))
        with self.assertRaises(PermissionError):server.workflow_settings(self.users['lead'],config)
        draft=server.workflow_legacy_smtp_draft(self.portal,{'fileId':file_id},self.users['account'])
        payload={**draft,'requestId':'mail-1'}
        first=server.workflow_legacy_enqueue_smtp(self.portal,payload,self.users['account'])
        self.assertEqual(first,server.workflow_legacy_enqueue_smtp(self.portal,payload,self.users['account']))
        with patch.object(server,'workflow_send_smtp',side_effect=TimeoutError('secret provider response')) as send:
            server.workflow_deliver_one();server.workflow_deliver_one()
        send.assert_called_once()
        with server.connect_db() as db:
            row=db.execute('SELECT * FROM workflow_outbox WHERE id=?',(first['deliveryId'],)).fetchone()
        self.assertEqual(row['status'],'uncertain')
        self.assertNotIn('secret provider',row['error'])

    def content_files(self, portal=None, *, legacy=False):
        portal=portal or self.portal
        plan,_,file_id=self.reviewed_semantic(portal)
        server.workflow_approve_file(portal,{'fileId':file_id},self.users['account'])
        self.approve_plan(plan,portal)
        batch=self.batch('content',portal)
        server.workflow_schedule_task(portal,{'batchId':batch['id'],'day':'2026-11-09','minutes':30},self.users['tech'])
        proposal={'title':'Название','description':'Описание','characteristics':[{'name':'Форма','value':'спрей'}]}
        with server.connect_db() as db:
            db.execute("UPDATE workflow_batches SET status='review',semantic_file_id=? WHERE id=?",(file_id,batch['id']))
            db.execute("UPDATE workflow_cards SET state='reviewed',result_json=? WHERE batch_id=?",(json.dumps(proposal),batch['id']))
            if legacy:
                original=server.workflow_batch(db,portal,batch['id'],self.users['tech'])
                snapshots={'1001':{'card':CARD,'content':proposal}}
                return plan,batch,{kind:server.workflow_make_file(db,original,kind,snapshots,self.users['tech'])
                                   for kind in ('main','description')}
        files=server.workflow_export_files(portal,{'batchId':batch['id']},self.users['tech'])['fileIds']
        return plan,batch,{self.file(f)['kind']:f for f in files}

    def returned(self,file_id,cell,value):
        from openpyxl import load_workbook
        book=load_workbook(io.BytesIO(self.file(file_id)['body']))
        book[book['_OptiCards'].cell(2,1).value][cell]=value
        raw=io.BytesIO();book.save(raw)
        payload={'fileId':file_id,'body':base64.b64encode(raw.getvalue()).decode()}
        preview=server.workflow_approve_file(self.portal,payload,self.users['account'],True,True)
        return server.workflow_approve_file(self.portal,{**payload,'previewHash':preview['hash']},self.users['account'],True)

    def test_content_approval_files_allow_feedback_and_fill_by_section_on_both_marketplaces(self):
        from openpyxl import load_workbook
        from openpyxl.styles import PatternFill

        headers = ['Карточка', 'Раздел', 'Поле', 'Было', 'Предложено', 'Согласовано', 'коммент/требуется уточнение']
        names = {'title': 'Заголовки', 'description': 'Описания', 'characteristics': 'Характеристики'}
        for portal in (self.portal, self.ozon):
            with self.subTest(portal=portal):
                _, batch, files = self.content_files(portal)
                self.assertEqual(list(files), list(names))
                for kind, file_id in files.items():
                    file = self.file(file_id)
                    self.assertTrue(file['name'].startswith(names[kind] + '_'))
                    workbook = load_workbook(io.BytesIO(file['body']))
                    sheet = workbook[workbook['_OptiCards']['A2'].value]
                    self.assertEqual([cell.value for cell in sheet[1]], headers)
                    self.assertEqual([row[0].value for row in sheet['B2:B' + str(sheet.max_row)]], [kind])
                    self.assertTrue(sheet.protection.sheet)
                    self.assertFalse(sheet.protection.formatCells)
                    self.assertTrue(sheet['D2'].protection.locked)
                    self.assertFalse(sheet['E2'].protection.locked)
                    self.assertFalse(sheet['F2'].protection.locked)
                    self.assertFalse(sheet['G2'].protection.locked)

                file_id = files['description']
                workbook = load_workbook(io.BytesIO(self.file(file_id)['body']))
                sheet = workbook[workbook['_OptiCards']['A2'].value]
                feedback = 'Уточните способ применения.'
                sheet['F2'] = 'Нет'
                sheet['G2'] = feedback
                sheet['G2'].fill = PatternFill('solid', fgColor='FFD966')
                returned = io.BytesIO()
                workbook.save(returned)
                payload = {'fileId': file_id, 'body': base64.b64encode(returned.getvalue()).decode()}
                preview = server.workflow_approve_file(portal, payload, self.users['account'], True, True)
                self.assertTrue(preview['rejected'])
                self.assertEqual({change['column']: change['after'] for change in preview['changes']}, {6: 'Нет', 7: feedback})
                accepted = server.workflow_approve_file(portal, {**payload, 'previewHash': preview['hash']}, self.users['account'], True)
                successor = self.file(accepted['fileId'])
                self.assertEqual(successor['status'], 'changes_requested')
                successor_book = load_workbook(io.BytesIO(successor['body']))
                successor_sheet = successor_book[successor_book['_OptiCards']['A2'].value]
                self.assertEqual((successor_sheet['F2'].value, successor_sheet['G2'].value), ('Нет', feedback))
                self.assertFalse(successor_sheet.protection.formatCells)
                self.assertEqual(self.batch('content', portal)['status'], 'changes_requested')

    def test_preexisting_combined_approval_file_can_be_returned_in_its_original_layout(self):
        from openpyxl import load_workbook

        _, batch, files = self.content_files(legacy=True)
        original = self.file(files['main'])
        snapshot = json.loads(original['snapshot_json'])
        snapshot['layoutVersion'] = 2
        workbook = load_workbook(io.BytesIO(original['body']))
        sheet = workbook[workbook['_OptiCards']['A2'].value]
        if sheet.max_column > 6:
            sheet.delete_cols(7, sheet.max_column - 6)
        sheet.protection.formatCells = True
        legacy = io.BytesIO()
        workbook.save(legacy)
        legacy_bytes = legacy.getvalue()
        with server.connect_db() as db:
            db.execute('UPDATE workflow_files SET body=?,snapshot_json=?,sha256=? WHERE id=?',
                       (legacy_bytes,json.dumps(snapshot),hashlib.sha256(legacy_bytes).hexdigest(),original['id']))
        file_ids = server.workflow_export_files(self.portal, {'batchId': batch['id']}, self.users['tech'])['fileIds']
        self.assertIn(files['main'], file_ids)
        self.assertEqual({self.file(file_id)['kind'] for file_id in file_ids}, {'main', 'description'})
        returned = self.returned(files['main'], 'E2', 'Название с правкой клиента')
        self.assertEqual(self.file(files['main'])['body'], legacy_bytes)
        self.assertEqual(self.file(returned['fileId'])['kind'], 'main')
        self.assertEqual(self.file(returned['fileId'])['status'], 'approved')
        self.returned(files['description'], 'F2', 'Нет')
        before = server.workflow_list(self.portal, self.users['tech'], batch['id'])['batch']
        content = {**before['cards'][0]['result'], 'description': 'Описание с правкой клиента'}
        server.workflow_review_card(self.portal, {'batchId': batch['id'], 'cardKey': '1001', 'content': content}, self.users['tech'])
        file_ids = server.workflow_export_files(self.portal, {'batchId': batch['id']}, self.users['tech'])['fileIds']
        sections = {self.file(file_id)['kind']: self.file(file_id) for file_id in file_ids}
        self.assertEqual(list(sections), ['title', 'description', 'characteristics'])
        self.assertEqual(sections['title']['status'], 'approved')
        self.assertEqual(sections['characteristics']['status'], 'approved')
        self.assertEqual(sections['description']['status'], 'review')
        server.workflow_approve_file(self.portal, {'fileId': sections['description']['id']}, self.users['account'])
        detail = server.workflow_list(self.portal, self.users['tech'], batch['id'])['batch']
        self.assertEqual(detail['status'], 'approved')
        self.assertEqual(detail['cards'][0]['result']['title'], 'Название с правкой клиента')

    def test_client_edits_to_section_files_merge_without_overwriting_other_sections(self):
        _,batch,files=self.content_files()
        title=self.returned(files['title'],'E2','Принятое наименование')
        description=self.returned(files['description'],'E2','Принятое описание')
        self.returned(files['characteristics'],'E2','аэрозоль')
        detail=server.workflow_list(self.portal,self.users['tech'],batch['id'])['batch']
        self.assertEqual(detail['cards'][0]['result']['title'],'Принятое наименование')
        self.assertEqual(detail['cards'][0]['result']['description'],'Принятое описание')
        self.assertEqual(detail['cards'][0]['result']['characteristics'],[{'name':'Форма','value':'аэрозоль'}])
        self.assertEqual(detail['status'],'approved')
        self.assertEqual(set(json.loads(self.file(title['fileId'])['snapshot_json'])['cards']['1001']['content']),{'title'})
        self.assertEqual(set(json.loads(self.file(description['fileId'])['snapshot_json'])['cards']['1001']['content']),{'description'})
        with server.connect_db() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM workflow_returns').fetchone()[0],3)

    def test_returning_sibling_section_keeps_rejected_card_in_review(self):
        _,batch,files=self.content_files()
        self.returned(files['title'],'F2','Нет')
        self.returned(files['description'],'E2','Принятое описание')
        detail=server.workflow_list(self.portal,self.users['tech'],batch['id'])['batch']
        self.assertEqual(detail['status'],'changes_requested')
        self.assertEqual(detail['cards'][0]['state'],'generated')
        self.assertEqual(detail['cards'][0]['result']['description'],'Принятое описание')
        with self.assertRaisesRegex(ValueError,'workflow_review_all_cards'):
            server.workflow_export_files(self.portal,{'batchId':batch['id']},self.users['tech'])

    def test_description_approval_survives_title_rework(self):
        _,batch,files=self.content_files()
        description=self.returned(files['description'],'E2','Принятое описание')
        server.workflow_approve_file(self.portal,{'fileId':files['characteristics']},self.users['account'])
        self.returned(files['title'],'F2','Нет')
        content=server.workflow_list(self.portal,self.users['tech'],batch['id'])['batch']['cards'][0]['result']
        server.workflow_review_card(self.portal,{'batchId':batch['id'],'cardKey':'1001','content':{**content,'title':'Исправленное название'}},self.users['tech'])
        ids=server.workflow_export_files(self.portal,{'batchId':batch['id']},self.users['tech'])['fileIds']
        current={self.file(f)['kind']:self.file(f) for f in ids}
        self.assertEqual(current['description']['status'],'approved')
        self.assertEqual(current['characteristics']['status'],'approved')
        self.assertEqual(current['title']['status'],'review')
        server.workflow_approve_file(self.portal,{'fileId':current['title']['id']},self.users['account'])
        self.assertEqual(self.batch('content')['status'],'approved')

    def test_revision_archives_old_tasks_keeps_approval_history_and_reuses_semantic(self):
        plan,old,file_id=self.reviewed_semantic()
        server.workflow_approve_file(self.portal,{'fileId':file_id},self.users['account'])
        self.approve_plan(plan)
        current=self.list()['plans'][0]
        result=server.workflow_revise_plan(self.portal,{**current,'periodId':plan['periodId'],'tasks':[t['key'] for t in current['tasks']],'title':'Исправленный план'},self.users['account'])
        self.assertEqual(result['version'],2)
        plans=self.list()['plans'];self.assertEqual(plans[0]['status'],'draft');self.assertEqual(plans[0]['approval'],{})
        with server.connect_db() as db:
            old_approval=json.loads(db.execute('SELECT approval_json FROM workflow_plan_versions WHERE period_id=? AND version=1',(plan['periodId'],)).fetchone()[0])
            self.assertIn('proof',old_approval)
            self.assertEqual(db.execute('SELECT status FROM workflow_batches WHERE id=?',(old['id'],)).fetchone()[0],'archived')
        new=next(b for b in self.list()['batches'] if b['kind']=='semantic' and b['planVersion']==2)
        self.assertEqual(new['status'],'approved')
        self.assertEqual(new['cards'][0]['state'],'reviewed')
        with self.assertRaisesRegex(ValueError,'version_conflict'):
            server.workflow_approve_file(self.portal,{'fileId':file_id},self.users['account'])
        with self.assertRaisesRegex(ValueError,'version_conflict'):
            server.workflow_review_card(self.portal,{'batchId':old['id'],'cardKey':'1001'},self.users['tech'])

    def test_plan_idempotency_rejects_different_payload_and_account_cannot_be_executor(self):
        self.plan()
        with self.assertRaisesRegex(ValueError,'version_conflict'):self.plan(title='Другая операция')
        with self.assertRaisesRegex(ValueError,'assignee_required'):self.plan(requestId='other',assignee='account')

    def test_producer_drains_more_than_eight_cards_and_notifies_once(self):
        cards=[{**CARD,'nmID':str(i),'cardKey':str(i),'sku':str(i)} for i in range(1001,1013)]
        with server.connect_db() as db:db.execute('UPDATE portals SET cards_snapshot_json=? WHERE id=?',(json.dumps(cards),self.portal))
        self.plan(cardKeys=[c['cardKey'] for c in cards])
        batch=self.batch();create=server.semantic_create_job
        source={'source':'mpstats-expanding','semanticCore':{'marketplace':'Wildberries','allKeywords':[SELECTED],'current':[]}}
        def enqueue(*args,**kwargs):return create(*args,**kwargs,source=source)
        worker=server.SemanticJobWorker(self.path)
        with patch.object(server,'semantic_create_job',side_effect=enqueue):
            for _ in range(15):server.workflow_process_batch(batch['id'])
            with server.connect_db() as db:
                jobs=[r[0] for r in db.execute('SELECT id FROM semantic_jobs')]
            self.assertEqual(len(jobs),8)
            with patch.object(server,'semantic_classify_query_batch',side_effect=lambda card,rows:[{**r,'relevance':'relevant','relevanceReason':'Назначение'} for r in rows]):
                for _ in range(25):
                    with server.connect_db() as db:active=[r[0] for r in db.execute("SELECT id FROM semantic_jobs WHERE status IN ('queued','classifying','saving','collecting')")]
                    for job in active:worker.step(job)
                    server.workflow_process_batch(batch['id'])
        self.assertEqual(self.batch()['status'],'review')
        with server.connect_db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM semantic_jobs').fetchone()[0],12)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM workflow_outbox').fetchone()[0],1)

    def test_unknown_paid_report_is_not_recreated_on_retry_or_plan_revision(self):
        self.plan();batch=self.batch()
        job=server.semantic_create_job(self.portal,CARD,'',self.users['account'],workflow_batch=batch['id'],source={'source':'mpstats-expanding','semanticCore':{'allKeywords':[SELECTED]}})
        with server.connect_db() as db:
            db.execute("UPDATE semantic_jobs SET status='failed',provider_json=? WHERE id=?",(json.dumps({'creating':True}),job['jobId']))
            db.execute("UPDATE workflow_cards SET job_id=?,state='failed' WHERE batch_id=?",(job['jobId'],batch['id']))
            db.execute("UPDATE workflow_batches SET status='partial' WHERE id=?",(batch['id'],))
        server.workflow_start_batch(self.portal,{'batchId':batch['id']},self.users['tech'])
        with patch.object(server,'semantic_create_job',side_effect=AssertionError('must retry the existing report')):
            server.workflow_process_batch(batch['id'])
        self.assertEqual(server.workflow_list(self.portal,self.users['tech'],batch['id'])['batch']['cards'][0]['error'],'semantic_report_creation_unknown')
        current=self.list()['plans'][0]
        server.workflow_revise_plan(self.portal,{**current,'periodId':current['id'],'tasks':[t['key'] for t in current['tasks']]},self.users['account'])
        new=next(b for b in self.list()['batches'] if b['kind']=='semantic' and b['planVersion']==2)
        with patch.object(server,'semantic_create_job',side_effect=AssertionError('must not recreate ambiguous report')):
            server.workflow_process_batch(new['id'])
        with server.connect_db() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM semantic_jobs').fetchone()[0],1)

    def test_content_cancellation_fences_late_model_response(self):
        plan,_,file_id=self.reviewed_semantic();self.approve_plan(plan)
        server.workflow_approve_file(self.portal,{'fileId':file_id},self.users['account'])
        batch=self.batch('content');server.workflow_start_batch(self.portal,{'batchId':batch['id']},self.users['tech']);server.workflow_process_batch(batch['id'])
        def late(*args,**kwargs):
            server.workflow_start_batch(self.portal,{'batchId':batch['id'],'action':'cancel'},self.users['tech'])
            return {'draftContent':{'title':'Поздний ответ','description':'Позднее описание','characteristics':[]}}
        with patch.object(server,'build_card_content_reoptimization',side_effect=late):server.workflow_process_batch(batch['id'])
        detail=server.workflow_list(self.portal,self.users['tech'],batch['id'])['batch']
        self.assertEqual(detail['status'],'cancelled');self.assertIsNone(detail['cards'][0]['result'])

    def test_assigned_ozon_technician_can_edit_local_drafts_but_not_credentials(self):
        self.plan(self.ozon)
        self.assertTrue(server.user_can_edit_card_content(self.users['tech'],self.ozon))
        self.assertFalse(server.user_can_edit_portal(self.users['tech'],self.ozon))
        server.ensure_ozon_portal_access(self.ozon,self.users['tech'],True,local_work=True)
        with self.assertRaises(PermissionError):server.ensure_ozon_portal_access(self.ozon,self.users['tech'],True)
        with self.assertRaises(PermissionError):server.ensure_ozon_portal_access(self.ozon,self.users['other'],True,local_work=True)

    def test_human_review_requires_estimated_time_and_portal_delete_cascades(self):
        self.plan();batch=self.batch()
        with server.connect_db() as db:db.execute("UPDATE workflow_cards SET state='ready' WHERE batch_id=?",(batch['id'],))
        with self.assertRaisesRegex(ValueError,'schedule_required'):
            server.workflow_review_card(self.portal,{'batchId':batch['id'],'cardKey':'1001'},self.users['tech'])
        with server.connect_db() as db:
            db.execute('DELETE FROM portals WHERE id=?',(self.portal,))
            for table in ['workflow_plans','workflow_plan_versions','workflow_batches','workflow_cards','workflow_files','workflow_returns','workflow_events','workflow_schedule','workflow_outbox']:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0,table)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_plan_revision_does_not_copy_content_after_product_facts_change(self):
        plan,batch,files=self.content_files()
        with server.connect_db() as db:db.execute('UPDATE portals SET cards_snapshot_json=? WHERE id=?',(json.dumps([{**CARD,'description':'Другой состав товара.'}]),self.portal))
        current=self.list()['plans'][0]
        server.workflow_revise_plan(self.portal,{**current,'periodId':current['id'],'tasks':[t['key'] for t in current['tasks']]},self.users['account'])
        new=next(b for b in self.list()['batches'] if b['kind']=='content' and b['planVersion']==2)
        self.assertEqual(new['status'],'planned')
        detail=server.workflow_list(self.portal,self.users['tech'],new['id'])['batch']
        self.assertIsNone(detail['cards'][0]['result'])
        self.assertEqual(detail['files'],[])

    def test_retry_keeps_exact_semantic_file_and_regeneration_is_explicit(self):
        plan,batch,files=self.content_files()
        with server.connect_db() as db:
            original=dict(db.execute('SELECT * FROM workflow_batches WHERE id=?',(batch['id'],)).fetchone())
            parent=dict(db.execute('SELECT * FROM workflow_batches WHERE id=?',(original['parent_id'],)).fetchone())
            source=self.file(original['semantic_file_id'])
            snapshot=json.loads(source['snapshot_json'])['cards']
            snapshot['1001']['final']['selected']=[{'query':'Другой запрос','wbCount':3}]
            later=server.workflow_make_file(db,parent,'semantic',snapshot,self.users['account'],'approved')
            db.execute("UPDATE workflow_cards SET state='failed' WHERE batch_id=?",(batch['id'],))
            db.execute("UPDATE workflow_batches SET status='partial' WHERE id=?",(batch['id'],))
        server.workflow_start_batch(self.portal,{'batchId':batch['id']},self.users['tech'])
        server.workflow_process_batch(batch['id'])
        with server.connect_db() as db:self.assertEqual(db.execute('SELECT semantic_file_id FROM workflow_batches WHERE id=?',(batch['id'],)).fetchone()[0],original['semantic_file_id'])
        server.workflow_start_batch(self.portal,{'batchId':batch['id'],'action':'cancel'},self.users['tech'])
        before=server.workflow_list(self.portal,self.users['tech'],batch['id'])['batch']['generation']
        server.workflow_start_batch(self.portal,{'batchId':batch['id'],'action':'regenerate'},self.users['tech'])
        after=server.workflow_list(self.portal,self.users['tech'],batch['id'])['batch']
        self.assertEqual(after['generation'],before+1)
        self.assertIsNone(after['cards'][0]['result'])

    def test_legacy_period_mutation_cannot_bypass_new_plan_version(self):
        plan=self.plan()
        with self.assertRaisesRegex(ValueError,'versioned_plan_required'):
            server.update_portal_work_period(self.portal,{'periodId':plan['periodId'],'action':'update','title':'Подмена'},self.users['account'])
        with self.assertRaisesRegex(ValueError,'versioned_plan_required'):
            server.ensure_work_period_link_target(self.portal,plan['periodId'],'content')

    def test_list_finishes_reader_before_nested_permission_connection(self):
        self.plan()
        original=server.user_can_access_portal;called=[]
        def access(user,portal):
            if user['login']=='tech' and not called:
                called.append(True);done=threading.Event();errors=[]
                def writer():
                    try:
                        with server.semantic_job_connection() as db:db.execute('UPDATE portals SET updated_at=CURRENT_TIMESTAMP WHERE id=?',(portal,))
                    except Exception as exc:errors.append(exc)
                    finally:done.set()
                thread=threading.Thread(target=writer);thread.start()
                self.assertTrue(done.wait(3),'permission check still holds a reader that blocks the writer')
                thread.join();self.assertEqual(errors,[])
            return original(user,portal)
        with patch.object(server,'user_can_access_portal',side_effect=access):self.list()
        self.assertEqual(called,[True])

    def test_new_period_delete_cancels_durable_jobs_and_requires_account(self):
        plan=self.plan();batch=self.batch()
        job=server.semantic_create_job(self.portal,CARD,'',self.users['account'],workflow_batch=batch['id'],source={'source':'mpstats-expanding','semanticCore':{'allKeywords':[SELECTED]}})
        with self.assertRaises(PermissionError):server.delete_portal_work_period(self.portal,plan['periodId'],self.users['tech'])
        server.delete_portal_work_period(self.portal,plan['periodId'],self.users['account'])
        with server.connect_db() as db:
            self.assertEqual(db.execute('SELECT status FROM semantic_jobs WHERE id=?',(job['jobId'],)).fetchone()[0],'cancelled')
            self.assertEqual(db.execute('SELECT COUNT(*) FROM workflow_batches').fetchone()[0],0)

    def test_smtp_attachment_is_exact_file_and_tls_context_is_verified(self):
        from unittest.mock import MagicMock
        _,_,file_id=self.reviewed_semantic();file=self.file(file_id);client=MagicMock();client.send_message.return_value={}
        config={'host':'smtp.example.invalid','port':465,'tls':'ssl','login':'fixture','password':'fixture-password','from':'service@example.invalid','fromName':'Компания, Отдел'}
        with patch.object(server.smtplib,'SMTP_SSL',return_value=client) as factory:
            server.workflow_send_smtp(config,{'deliveryId':'test-id','to':'client@example.invalid','subject':'Проверка','body':'Файл на согласование'},file)
        self.assertEqual(factory.call_args.kwargs['timeout'],20)
        self.assertTrue(factory.call_args.kwargs['context'].check_hostname)
        message=client.send_message.call_args.args[0]
        self.assertEqual(next(message.iter_attachments()).get_payload(decode=True),file['body'])
        self.assertEqual(str(message['Message-ID']),'<test-id@opticards.weboptai.ru>')

    def test_moving_one_calendar_slot_preserves_other_day_parts(self):
        self.plan();batch=self.batch('content')
        for day in ['2026-11-09','2026-11-12']:
            server.workflow_schedule_task(self.portal,{'batchId':batch['id'],'day':day,'minutes':120},self.users['tech'])
        server.workflow_schedule_task(self.portal,{'batchId':batch['id'],'day':'2026-11-10','minutes':180,'moveFrom':'2026-11-09'},self.users['tech'])
        detail=server.workflow_list(self.portal,self.users['tech'],batch['id'])['batch']
        self.assertEqual({s['day']:s['minutes'] for s in detail['schedule']},{'2026-11-10':180,'2026-11-12':120})


if __name__=='__main__':unittest.main()
