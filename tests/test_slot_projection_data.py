"""Actual loopback consumer proof: busy instants survive rule-zone changes."""

import csv
import io
import unittest

from slot_data import list_zones
from slot_qa_support import SlotAcceptance
from test_slot_data import available, interval, query, rules, workspace


@unittest.skipUnless('Asia/Kathmandu' in list_zones(),'IANA tzdata unavailable')
class SlotProjectionTransport(SlotAcceptance):
    def test_timezone_change_preserves_absolute_blockers_and_stales_old_export(self):
        init = self.state()
        search = query('2026-12-21',duration=15,step=15)
        self.assertIn('Asia/Kathmandu',self.api('GET','/api/zones')['zones'])
        self.assertIsNone(self.app.disk())
        draft = workspace('Asia/Kathmandu',{'1':rules([('09:00','10:30')],[('09:45','10:00')])},
                          busy=[interval('2026-12-21T09:00+05:45','2026-12-21T09:30+05:45')])
        v1 = self.cas('PUT','/api/workspace',draft,rev=init['revision'])
        self.assertEqual(v1['busy'],[interval('2026-12-21T03:15Z','2026-12-21T03:45Z')])
        checkpoint = self.app.disk()
        before = self.cas('POST','/api/suggest',search)['suggestions']
        self.assertEqual(available(before),['09:30','10:00','10:15'])
        self.assertTrue(before['slots'][0]['start'].endswith('+05:45'))
        attachment = self.app.api('POST','/api/suggest',{'revision':v1['revision'],**search,'format':'csv'})
        self.assertEqual(attachment.status,200)
        rows = list(csv.DictReader(io.StringIO(attachment.body.decode('utf-8-sig'))))
        self.assertEqual(rows,[{**slot,'zone':'Asia/Kathmandu'} for slot in before['slots']])
        self.assertEqual(self.app.disk(),checkpoint)
        self.assertEqual(self.app.api('GET','/api/backup').body,checkpoint[0])
        config = {key:value for key,value in v1.items() if key not in ('revision','schema')}
        v2 = self.cas('PUT','/api/workspace',{**config,'zone':'UTC'})
        self.assertEqual(v2['busy'],v1['busy'])
        self.assertEqual(v2['weekly'],v1['weekly'])
        self.assertEqual(v2['revision'],v1['revision']+1)
        checkpoint = self.app.disk()
        stale = self.cas('POST','/api/suggest',{**search,'format':'csv'},rev=v1['revision'],expect=409)
        self.assertEqual(stale['error'],'stale')
        now = self.cas('POST','/api/suggest',search)['suggestions']
        self.assertEqual(available(now),['09:00','09:15','09:30','10:00','10:15'])
        self.assertTrue(now['slots'][0]['start'].endswith('+00:00'))
        self.assertEqual(self.app.disk(),checkpoint)
        self.app.stop()
        self.app.start()
        self.assertEqual(self.cas('POST','/api/suggest',search)['suggestions'],now)
        self.assertEqual(self.app.disk(),checkpoint)
