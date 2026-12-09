"""실행: python -m unittest test_osaka_purchase_data -v (API 키·추가 패키지 없음)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from copy import deepcopy
import unittest
from unittest.mock import patch
from urllib.error import URLError
import osaka_purchase_data as m


class PurchaseDataTests(unittest.TestCase):
    def test_small_pack_total_vs_large_pack_unit(self):
        r=m.build_comparison(4)
        self.assertEqual(r['lowest_total_id'],'A')
        self.assertEqual(r['lowest_unit_ids'],['A'])
        self.assertEqual(r['products'][0]['leftover_units'],2)

    def test_large_quantity_prefers_large_pack(self):
        r=m.build_comparison(18)
        self.assertEqual(r['lowest_total_id'],'A')
        self.assertEqual(r['products'][0]['quantity'],3)

    def test_budget_hold(self):
        self.assertEqual(m.build_comparison(4,3000)['status'],'budget_hold')

    def test_zero_need_does_not_buy_one_pack(self):
        r=m.build_comparison(0)
        self.assertEqual(r['status'],'no_purchase_needed')
        self.assertTrue(all(p['quantity']==0 for p in r['products']))

    def test_current_owned_not_past_history(self):
        self.assertEqual(m.build_comparison(4,owned_units=4)['status'],'no_purchase_needed')
        self.assertEqual(m.build_comparison(4,owned_units=2)['shortage'],2)

    def test_medicine_not_ranked_as_cooling_sheet(self):
        r=m.build_comparison(group='medicated_patch')
        self.assertEqual(r['status'],'purpose_check')
        self.assertIsNone(r['recommended'])
        with self.assertRaises(ValueError): m.build_comparison(group='all')

    def test_no_fake_fx_on_network_failure(self):
        with patch.object(m,'urlopen',side_effect=URLError('offline')):
            fx=m.get_fx('live')
        self.assertFalse(fx['ok'])
        r=m.build_comparison(fx=fx)
        self.assertEqual(r['status'],'compare_only')
        self.assertIsNone(r['lowest_total_id'])
        self.assertTrue(all(p['total_krw'] is None for p in r['products']))

    def test_invalid_quantities(self):
        for val in [-1,1.5,True]:
            with self.assertRaises(ValueError): m.build_comparison(val)

    def test_context_preserved_budget_and_no_personal_history(self):
        ctx={'today':'2026-12-11','demo_scene':'day2_evening',
             'trip':{'destination':'오사카','currency':'KRW','budget':800000,'start_date':'2026-12-10'},
             'calendar_events':[{'id':'keep'}], 'spending':{'records':[{'item_name':'private'}]}}
        original=deepcopy(ctx)
        r=m.attach_osaka_purchase_data(ctx)
        self.assertEqual(ctx,original)
        self.assertEqual(r['trip']['budget'],800000)
        self.assertEqual(r['calendar_events'],ctx['calendar_events'])
        self.assertEqual(r['spending'],ctx['spending'])
        self.assertNotIn('trip_spent',r['spending'])
        self.assertFalse(r['purchase_data_detail']['personal_history_used'])
        self.assertEqual(len(r['products']),5)

    def test_scene_ledger_totals(self):
        ctx={'trip':{'destination':'오사카','currency':'KRW','budget':800000}}
        for scene,spent in [('before_trip',0),('day2_morning',101600),('day2_evening',121600)]:
            value={**ctx,'demo_scene':scene,'spending':{'trip_spent':spent,'trip_expenses':[{'amount':spent}]}}
            r=m.attach_osaka_purchase_data(value)
            self.assertEqual(r['spending'],value['spending'])
            self.assertEqual(r['purchase_data_detail']['ledger_total'],spent)


if __name__=='__main__': unittest.main()
