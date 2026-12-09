import base64
import copy
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch, Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
import httpx

from app import bilder_bruecke as bridge, bilder_speicher as store
from app.bilder_upload import sichern, auftraege
from bridge.worker import Journal, run_job
from bridge.sql import Database, shape, targets

ID = '00000000-0000-0000-0000-000000000001'
WORKER = '00000000-0000-0000-0000-000000000002'
OTHER = '00000000-0000-0000-0000-000000000003'


def image():
    out = BytesIO()
    Image.new('RGB', (30, 30), 'blue').save(out, 'PNG')
    return out.getvalue()


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {'BILDER_DIR': self.tmp.name,
            'BILDER_BRUECKE_AKTIV': '1', 'BILDER_BRUECKE_TOKEN': 'x' * 40})
        self.env.start()
        app = FastAPI()
        app.include_router(bridge.router)
        self.client = TestClient(app)
        self.headers = {'Authorization': 'Bearer ' + 'x' * 40}
        self.job = {'id': ID, 'artikel': ID, 'sku': '1036', 'api_ziel': 'https://example.org/api/eazybusiness',
                    'v1_id': 2488, 'v1_vorher': [[40, 2488, '2-2-1', '', 1]],
                    'vorher_vorschau': '', 'dateiname': 'krautl-' + ID + '.png',
                    'status': 'sendet', 'revision': 0, 'bruecke': True}
        store.zwischenstand({'id': ID, 'bilder': []}, 0, self.job['api_ziel'])
        sichern(self.job, image())

    def test_removal_only_delivered_to_version_two(self):
        self.job['operation']='entfernen_shop'
        sichern(self.job)
        old=self.client.post('/bilder-bruecke/poll',headers=self.headers,json={'worker':WORKER})
        self.assertIsNone(old.json()['auftrag'])
        with self.assertRaises(ValueError):bridge.bereit(entfernen=True)
        new=self.client.post('/bilder-bruecke/poll',headers=self.headers,json={'worker':WORKER,'protokoll':2})
        self.assertEqual(new.json()['auftrag']['operation'],'entfernen_shop')
        bridge.bereit(entfernen=True)

    def tearDown(self):
        self.client.close()
        self.env.stop()
        self.tmp.cleanup()

    def poll(self, worker=WORKER):
        return self.client.post('/bilder-bruecke/poll', json={'worker': worker}, headers=self.headers)

    def test_separate_token_required_even_with_cookie(self):
        self.assertEqual(self.client.post('/bilder-bruecke/poll', json={'worker': WORKER},
            headers={'Cookie': 'session=fake'}).status_code, 401)
        with patch.dict(os.environ, {'BILDER_BRUECKE_AKTIV': '0'}):
            self.assertEqual(self.poll().status_code, 401)

    def test_update_release_uses_machine_auth_through_real_app_middleware(self):
        from app.main import app
        with store.datenbank() as db:
            db.execute('CREATE TABLE bildbruecke_update_sperre (worker TEXT PRIMARY KEY, bis REAL NOT NULL)')
            db.execute('INSERT INTO bildbruecke_update_sperre VALUES (?, ?)', (WORKER, 9999999999))
        client = TestClient(app)
        try:
            path = '/bilder-bruecke/update-fertig'
            self.assertEqual(401, client.post(path, json={'worker': WORKER}).status_code)
            self.assertEqual(200, client.post(path, headers=self.headers,
                json={'worker': WORKER, 'protokoll': 3}).status_code)
            with store.datenbank() as db:
                self.assertEqual([], db.execute('SELECT * FROM bildbruecke_update_sperre').fetchall())
        finally:
            client.close()

    def test_claim_is_persistent_and_not_reassigned(self):
        self.assertEqual(self.poll().json()['auftrag']['bruecke_lieferungen'], 1)
        self.assertIsNone(self.poll(OTHER).json()['auftrag'])
        self.assertEqual(self.poll().json()['auftrag']['bruecke_lieferungen'], 2)
        bridge.bereit()

    def test_hidden_or_revised_article_never_delivered(self):
        with store.datenbank() as db:
            db.execute('UPDATE artikel SET revision=1 WHERE id=?', (ID,))
        self.assertIsNone(self.poll().json()['auftrag'])
        self.assertEqual(auftraege()[0]['status'], 'unklar')

    def test_worker_cannot_complete_someone_elses_job(self):
        self.poll()
        r = self.client.post('/bilder-bruecke/ergebnis', headers=self.headers,
            json={'worker': OTHER, 'auftrag': ID, 'erfolgreich': True, 'bild': 2731})
        self.assertEqual(r.status_code, 409)

    def test_failure_is_not_requeued(self):
        self.poll()
        r = self.client.post('/bilder-bruecke/ergebnis', headers=self.headers,
            json={'worker': WORKER, 'auftrag': ID, 'erfolgreich': False})
        self.assertEqual(r.json()['status'], 'unklar')
        self.assertIsNone(self.poll().json()['auftrag'])

    def test_no_false_success_on_readback_failure(self):
        self.poll()
        with patch('app.bilder_bruecke.bestaetigen', side_effect=ValueError('not confirmed')):
            r = self.client.post('/bilder-bruecke/ergebnis', headers=self.headers,
                json={'worker': WORKER, 'auftrag': ID, 'erfolgreich': True, 'bild': 2731})
        self.assertEqual(r.json()['status'], 'unklar')
        self.assertIsNotNone(self.poll().json()['auftrag'])

    def test_geplante_fortsetzung_nur_an_aktualisierten_urspruenglichen_worker(self):
        self.poll()
        job = auftraege()[0]
        job.update(status='unklar', bruecke_fortsetzen={'geplant': 'jetzt'})
        sichern(job)
        update = self.client.post('/bilder-bruecke/update-vorbereiten', headers=self.headers,
                                  json={'worker': WORKER, 'protokoll': 2})
        self.assertEqual(200, update.status_code)
        self.assertIsNone(self.poll().json()['auftrag'])
        self.assertIsNone(self.client.post('/bilder-bruecke/poll', headers=self.headers,
                           json={'worker': OTHER, 'protokoll': 3}).json()['auftrag'])
        body = {'worker': WORKER, 'auftrag': ID, 'erfolgreich': False}
        self.assertEqual(409, self.client.post('/bilder-bruecke/ergebnis', headers=self.headers, json=body).status_code)
        r = self.client.post('/bilder-bruecke/poll', headers=self.headers, json={'worker': WORKER, 'protokoll': 3})
        self.assertTrue(r.json()['auftrag']['nur_fortsetzen'])
        self.assertEqual(409, self.client.post('/bilder-bruecke/ergebnis', headers=self.headers,
                         json={**body, 'worker': OTHER}).status_code)
        self.assertEqual(409, self.client.post('/bilder-bruecke/ergebnis', headers=self.headers,
                         json={**body, 'protokoll': 2}).status_code)
        self.assertEqual(200, self.client.post('/bilder-bruecke/ergebnis', headers=self.headers, json=body).status_code)
        self.assertIsNone(self.client.post('/bilder-bruecke/poll', headers=self.headers,
                          json={'worker': WORKER, 'protokoll': 3}).json()['auftrag'])

    def test_programmupdate_ohne_fortsetzung_sperrt_auch_protokoll_drei(self):
        self.poll()
        job = auftraege()[0]
        job['status'] = 'unklar'
        sichern(job)
        with patch.dict(os.environ, {'BILDER_BRUECKE_WORKER_ID': WORKER}):
            body = {'worker': WORKER, 'protokoll': 3, 'alle_versionen': True}
            self.assertEqual(409, self.client.post('/bilder-bruecke/update-vorbereiten',
                headers=self.headers, json={**body, 'worker': OTHER}).status_code)
            self.assertEqual(200, self.client.post('/bilder-bruecke/update-vorbereiten',
                headers=self.headers, json=body).status_code)
        # A new, separately approved job can wait, but must not be delivered during the update.
        new = {**job, 'id': OTHER, 'status': 'sendet'}
        new.pop('bruecke_worker', None)
        new.pop('bruecke_lieferungen', None)
        sichern(new, image())
        self.assertIsNone(self.client.post('/bilder-bruecke/poll', headers=self.headers,
            json={'worker': WORKER, 'protokoll': 3}).json()['auftrag'])
        self.client.post('/bilder-bruecke/update-fertig', headers=self.headers, json={'worker': OTHER})
        self.assertIsNone(self.poll().json()['auftrag'])
        self.client.post('/bilder-bruecke/update-fertig', headers=self.headers, json={'worker': WORKER})
        self.assertEqual(OTHER, self.poll().json()['auftrag']['id'])
        self.assertEqual('unklar', next(j for j in auftraege() if j['id'] == ID)['status'])

    def test_programmupdate_stoppt_keinen_laufenden_auftrag(self):
        with patch.dict(os.environ, {'BILDER_BRUECKE_WORKER_ID': WORKER}):
            self.assertEqual(409, self.client.post('/bilder-bruecke/update-vorbereiten',
                headers=self.headers, json={'worker': WORKER, 'protokoll': 3,
                                             'alle_versionen': True}).status_code)


class WorkerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.journal = Journal(Path(self.tmp.name) / 'jobs.sqlite3')
        self.job = {'id': ID, 'sku': '1036', 'datei': base64.b64encode(image()).decode(),
                    'bruecke_lieferungen': 1}
        self.sql = Mock()
        self.sql.prepare.return_value = {'original': 'backup'}
        self.sql.discover.return_value = {'image': 2731}
        self.api = Mock()

    def tearDown(self):
        self.journal.db.close()
        self.tmp.cleanup()

    def runjob(self):
        return run_job(self.job, self.sql, self.api, self.journal, ['1036'])

    def test_success_and_repeat_do_not_duplicate_any_write(self):
        self.assertTrue(self.runjob()['erfolgreich'])
        self.job['bruecke_lieferungen'] += 1
        self.assertTrue(self.runjob()['erfolgreich'])
        self.api.upload.assert_called_once()
        self.sql.replace.assert_called_once()

    def test_lost_upload_response_can_be_read_back(self):
        self.api.upload.side_effect = httpx.ReadTimeout('lost')
        self.assertTrue(self.runjob()['erfolgreich'])
        self.api.upload.assert_called_once()

    def test_uncertain_import_never_replayed(self):
        self.sql.discover.side_effect = ValueError('not yet found')
        with self.assertRaises(ValueError): self.runjob()
        self.sql.discover.side_effect = None
        self.assertTrue(self.runjob()['erfolgreich'])
        self.api.upload.assert_called_once()

    def test_http_failure_is_saved_without_secrets_and_never_replayed(self):
        response = httpx.Response(413, request=httpx.Request('POST', 'https://example.test/secret'),
                                  text='private response body')
        self.api.upload.side_effect = httpx.HTTPStatusError('private message', request=response.request,
                                                          response=response)
        self.sql.discover.side_effect = ValueError('not found')
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.runjob()
        state = self.journal.get(ID)
        self.assertEqual({'typ': 'http_fehler', 'http_status': 413}, state['import_antwort'])
        self.assertEqual('import_versucht', state['phase'])
        self.api.upload.assert_called_once()
        self.sql.replace.assert_not_called()

    def test_timeout_remains_unknown_and_success_requires_readback(self):
        self.api.upload.side_effect = httpx.ReadTimeout('secret URL')
        self.assertTrue(self.runjob()['erfolgreich'])
        self.assertEqual({'typ': 'transport_fehler', 'fehlerklasse': 'ReadTimeout'},
                         self.journal.get(ID)['import_antwort'])
        self.sql.discover.assert_called_once()
        self.sql.confirm.assert_called_once()

    def test_fortsetzung_verwendet_lokales_journal_und_sendet_keinen_upload(self):
        self.sql.discover.side_effect = ValueError('Kein eindeutig neues Shopbild')
        with self.assertRaises(ValueError):
            self.runjob()
        self.job.update(nur_fortsetzen=True, bruecke_lieferungen=2)
        self.sql.discover.side_effect = None
        self.assertTrue(self.runjob()['erfolgreich'])
        self.assertTrue(self.runjob()['erfolgreich'])
        self.assertTrue(self.sql.discover.call_args.kwargs['reparatur'])
        self.api.upload.assert_called_once()
        self.sql.replace.assert_called_once()

    def test_fortsetzung_ohne_lokales_journal_laedt_nichts_hoch(self):
        self.job['nur_fortsetzen'] = True
        with self.assertRaisesRegex(ValueError, 'Importphase'):
            self.runjob()
        self.api.upload.assert_not_called()
        self.sql.replace.assert_not_called()

    def test_sql_findet_bytegleich_wiederverwendetes_bild_nur_in_neuen_zuordnungen(self):
        adapter = Database({})
        db = Mock()
        adapter.connect = Mock(return_value=db)
        vorher = [[1, 40, 2488, 2, 1, 0, 1, 0, 'original', 'alte_version']]
        original = copy.deepcopy(vorher)
        original[0][-1] = 'neue_version'
        zusatz = [[2, 40, 2000, 2, 1, 0, 2, 0, '', 'v'],
                  [3, 40, 2000, 1, 0, 0, 1, 0, '', 'v']]
        adapter.rows = Mock(return_value=original + zusatz)
        adapter.seo = Mock(return_value=[])
        adapter.data = Mock(side_effect=lambda _, im: b'alte Datei' if im == 2488 else image())
        ausgang = {'article': 40, 'rows': vorher, 'max_image': 2500, 'seo': [],
                   'original': base64.b64encode(b'alte Datei').decode()}
        ergebnis = adapter.discover({'v1_id': 2488}, ausgang, image(), reparatur=True)
        self.assertTrue(ergebnis['reused'])
        self.assertEqual(zusatz, ergebnis['added'])
        self.assertEqual(original, ergebnis['gepruefter_ausgang']['rows'])
        with self.assertRaisesRegex(ValueError, 'Auftragsdatei'):
            adapter.discover({'v1_id': 2488}, ausgang, b'andere Datei', reparatur=True)

    def test_lost_sql_commit_only_reads_on_resume(self):
        self.sql.replace.side_effect = ConnectionError('commit response lost')
        self.sql.confirm.side_effect = [ValueError('not yet visible'), None]
        with self.assertRaises(ValueError): self.runjob()
        self.assertTrue(self.runjob()['erfolgreich'])
        self.sql.replace.assert_called_once()

    def test_missing_journal_refuses_old_delivery(self):
        self.job['bruecke_lieferungen'] = 2
        with self.assertRaises(ValueError): self.runjob()
        self.api.upload.assert_not_called()
        self.sql.replace.assert_not_called()

    def test_changed_payload_and_unapproved_sku_refused(self):
        self.runjob()
        self.job['sku'] = 'OTHER'
        with self.assertRaises(ValueError): self.runjob()
        self.job['sku'] = '1036'
        self.job['datei'] += 'AAAA'
        with self.assertRaises(ValueError): self.runjob()

    def test_sql_target_preserves_ids_accounts_positions_and_pos(self):
        rows = [[1,40,2488,2,1,0,1,0,'name','a'],
                [2,40,2488,30,0,1,1,0,'name','b'],
                [3,40,2488,30,0,2,2,0,'name','c'],
                [4,40,2488,7,8,0,1,0,'name','d'],
                [5,40,2365,2,1,0,2,0,'name','e']]
        result = Database({}).expected({'v1_id': 2488}, {'rows': rows}, {'image': 2731})
        self.assertEqual([r[2] for r in result], [2731,2731,2731,2488,2365])
        for old, new in zip(rows,result):
            self.assertEqual(old[:2]+old[3:], new[:2]+new[3:])
        self.assertEqual(len(targets(rows,2488)),3)

    def test_sql_commit_contains_receipt_and_native_ebay_update(self):
        adapter=Database({})
        adapter.preflight=Mock()
        db=Mock();cur=db.cursor.return_value
        adapter.connect=Mock(return_value=db)
        cur.fetchone.side_effect=[None, (0,), (0,)]
        before={'article':40,'rows':[[1,40,2488,30,0,2,2,0,'name','v']],
                'original':base64.b64encode(image()).decode(),'seo':[]}
        imported={'image':2731,'rows':before['rows']+[[2,40,2731,2,1,0,1,0,'','w']],
                  'added':[[2,40,2731,2,1,0,1,0,'','w']]}
        job={**self.job,'v1_id':2488}
        adapter.rows=Mock(side_effect=[imported['rows'],adapter.expected(job,before,imported)])
        adapter.seo=Mock(return_value=[]);adapter.data=Mock(return_value=image())
        adapter.replace(job,before,imported)
        statements=[call.args[0] for call in cur.execute.call_args_list]
        self.assertTrue(any('EXEC dbo.spUpdateEbayBilderLaufendGeplant' in s for s in statements))
        self.assertTrue(any('INSERT INTO KrautlBilddienst.Auftrag' in s for s in statements))
        self.assertFalse(any('DELETE FROM dbo.tBild ' in s for s in statements))
        db.commit.assert_called_once();db.rollback.assert_not_called()

    def test_concurrent_sql_change_rolls_back_without_assignment_writes(self):
        adapter=Database({});adapter.preflight=Mock()
        db=Mock();cur=db.cursor.return_value;cur.fetchone.return_value=None
        adapter.connect=Mock(return_value=db);adapter.rows=Mock(return_value=['changed'])
        with self.assertRaises(ValueError):
            adapter.replace(self.job,{'article':40},{'rows':[]})
        db.rollback.assert_called_once();db.commit.assert_not_called()
        self.assertFalse(any(call.args[0].startswith(('DELETE','UPDATE')) for call in cur.execute.call_args_list))


if __name__ == '__main__':
    unittest.main()
