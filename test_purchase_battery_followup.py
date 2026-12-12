"""Exact user-reported inputs + actual node follow-up. Offline model only."""
import unittest,types,io,tempfile
from contextlib import redirect_stdout
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
import db_init
from purchase_terminal_test import install_offline_model,initial_context
from purchase_candidate_filter import candidate_pool,classify_request

class BatteryFollowupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        p=patch.object(db_init,'DB_PATH',Path(self.tmp.name)/'offline.db');p.start();self.addCleanup(p.stop)
        self.config=install_offline_model()
        import purchase_nodes
        purchase_nodes.llm_small=self.config.llm_small;purchase_nodes.llm_large=self.config.llm_large
        self.node=purchase_nodes.purchase_advisor_node;self.context=initial_context()
        self.state={'request_type':'purchase_consultation','messages':[],'context_data':deepcopy(self.context)}
    def query(self,text,refresh_context=False):
        if refresh_context:self.state['context_data']=deepcopy(self.context)
        self.state['messages'].append(types.SimpleNamespace(type='human',content=text))
        for model in (self.config.llm_small,self.config.llm_large):model.products=self.context['products']
        with redirect_stdout(io.StringIO()):result=self.node(self.state)
        self.state.update(result);return result['draft_proposal']
    def test_reported_four_inputs(self):
        for text in ['으, 배터리가 다 떨어질 것 같아. 어떡하지?','배터리가 없어. 충전기를 사야되나?']:
            p=self.query(text)
            self.assertEqual(p['decision'],'hold')
            self.assertTrue(p['candidates'])
            self.assertTrue(all(r['comparison_group'].startswith('battery_') for r in p['candidates']))
        for text in ['C 타입이야','배터리 C 타입인데, 뭐를 사야돼?']:
            p=self.query(text,refresh_context=True)
            self.assertEqual(p['decision'],'recommend')
            self.assertEqual({r['id'] for r in p['final_recommendations']},{'OSAKA_BATTERY_B02'})
    def test_paraphrases_do_not_fall_back_to_care(self):
        for text in ['배터리 5퍼센트 남았어','핸드폰이 꺼질 것 같아','밧데리 얼마 안 남았어','my battery is dying','배터리 C 타입인데 뭐 살까']:
            with self.subTest(text=text):
                rows=candidate_pool(text,self.context['products'])
                self.assertTrue(rows)
                self.assertTrue(all(p['comparison_group'].startswith('battery_') for p in rows))
    def test_latest_connector_reply_wins(self):
        self.query('배터리가 없어')
        self.assertEqual(len(self.query('라이트닝이야',True)['final_recommendations']),1)
        self.assertEqual({r['id'] for r in self.query('C 타입이야',True)['final_recommendations']},{'OSAKA_BATTERY_B02'})
    def test_new_purpose_does_not_stay_battery(self):
        self.query('배터리 C 타입인데 뭐 사야돼')
        p=self.query('마사지를 받고 싶어',True)
        self.assertTrue(all(r['comparison_group'].startswith(('manual_','air_')) for r in p['final_recommendations']))
    def test_standalone_connector_does_not_choose_cooling_sheet(self):
        p=self.query('C 타입이야')
        self.assertTrue(p['final_recommendations'])
        self.assertTrue(all(r['comparison_group']=='battery_usb_c' for r in p['final_recommendations']))

if __name__=='__main__':unittest.main(verbosity=2)
