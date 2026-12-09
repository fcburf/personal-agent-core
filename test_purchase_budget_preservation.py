"""python -m unittest test_purchase_budget_preservation -v; no API or catalogue required."""
import unittest
from copy import deepcopy
from unittest.mock import patch
import osaka_purchase_data as m

class PreserveLeadContext(unittest.TestCase):
    def enrich(self,ctx):
        with patch.object(m,'get_products',return_value=[]):
            return m.attach_osaka_purchase_data(ctx)

    def test_all_demo_scenes_preserve_lead_spending(self):
        for scene in ['before_trip','day2_morning','day2_evening']:
            with self.subTest(scene=scene):
                ctx={'demo_scene':scene,'trip':{'budget':800000,'currency':'KRW'},
                     'spending':{'trip_spent':121600,'weekly_total':777,'records':[{'item_name':'lead data','price':800,'currency':'JPY'}],
                                 'monthly_budget':None,'custom':{'source':'lead'}},
                     'trip_schedule':[{'date':'2026-12-09','events':[]}],
                     'weather':[{'condition':'rain'}],'biometrics':{'steps_today':1000}}
                original=deepcopy(ctx);r=self.enrich(ctx)
                self.assertEqual(ctx,original)
                for key in original:self.assertEqual(r[key],original[key])
                self.assertEqual(r['purchase_data_detail']['ledger_total'],121600)
                self.assertEqual(r['trip']['budget']-r['spending']['trip_spent'],678400)

    def test_changed_lead_values_are_not_replaced(self):
        ctx={'demo_scene':'day2_morning','trip':{'budget':550000,'currency':'KRW'},
             'spending':{'trip_spent':234567,'trip_expenses':[{'amount':234567}]}}
        r=self.enrich(ctx)
        self.assertEqual(r['trip'],ctx['trip']);self.assertEqual(r['spending'],ctx['spending'])
        self.assertEqual(r['purchase_data_detail']['ledger_total'],234567)

    def test_missing_spending_is_not_invented(self):
        ctx={'demo_scene':'before_trip','trip':{'budget':800000,'currency':'KRW'}}
        r=self.enrich(ctx);self.assertNotIn('spending',r)
        self.assertIsNone(r['purchase_data_detail']['ledger_total'])

    def test_zero_none_and_empty_spending_are_kept(self):
        for spending in [{'trip_spent':0},{'trip_spent':None},{},None]:
            with self.subTest(spending=spending):
                ctx={'demo_scene':'day2_evening','trip':{'currency':'KRW','budget':800000},'spending':spending}
                self.assertEqual(self.enrich(ctx)['spending'],spending)

    def test_repeated_attachment_does_not_accumulate_spending(self):
        ctx={'demo_scene':'day2_evening','trip':{'currency':'KRW','budget':800000},'spending':{'trip_spent':121600}}
        once=self.enrich(ctx);twice=self.enrich(once)
        self.assertEqual(once,twice)

if __name__=='__main__':unittest.main()
