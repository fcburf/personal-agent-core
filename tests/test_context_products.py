import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from copy import deepcopy
import unittest
from osaka_context_products import evaluate_product,shortlist_for_context
from osaka_purchase_data import get_products


class ContextProductTests(unittest.TestCase):
    def setUp(self):
        self.products={p['id']:p for p in get_products('all')}
        self.ctx={'today':'2026-12-10','checked_at':'2026-12-10T20:30:00+09:00','available_minutes':20,
                  'trip':{'destination':'오사카','currency':'KRW','budget':800000,'end_date':'2026-12-11'},
                  'spending':{'trip_spent':121600},'fx':{'ok':True,'rate':9.5},
                  'trip_schedule':[{'date':'2026-12-11','events':[{'walking_level':'많음'}]}],
                  'biometrics':{'recent':[{'date':'2026-12-10','fatigue_level':5}]}}
        self.obs={'checked_at':'2026-12-10T20:25:00+09:00','evidence_url':'https://example.invalid/test-only',
                  'in_stock':True,'is_open':True,'detour_minutes':5,'shopping_minutes':5,'arrival_minutes':3,'minutes_until_close':60}
    def test_unknown_store_is_not_available(self):
        r=evaluate_product(self.products['A'],self.ctx)
        self.assertEqual(r['status'],'needs_confirmation')
    def test_recent_evidence_allows_logistics_check(self):
        r=evaluate_product(self.products['A'],self.ctx,observation=self.obs)
        self.assertEqual(r['status'],'logistics_checked')
    def test_stale_evidence_rejected(self):
        self.obs['checked_at']='2026-12-09T20:25:00+09:00'
        self.assertEqual(evaluate_product(self.products['A'],self.ctx,observation=self.obs)['status'],'needs_confirmation')
    def test_detour_exceeds_available(self):
        self.obs['detour_minutes']=25
        r=evaluate_product(self.products['A'],self.ctx,observation=self.obs)
        self.assertEqual(r['status'],'excluded')
    def test_outdoor_ac_is_excluded(self):
        r=evaluate_product(self.products['G1'],self.ctx,{'use_place':'outdoors'})
        self.assertEqual(r['status'],'excluded')
    def test_japan_only_not_recommended_for_return(self):
        r=evaluate_product(self.products['G1'],self.ctx,{'use_after_return':True})
        self.assertTrue(any('일본' in b for b in r['blocks']))
    def test_shipping_after_trip(self):
        fixture=deepcopy(self.products['G1']);fixture['shipping_earliest_date']='2026-12-12'
        r=evaluate_product(fixture,self.ctx,{'purchase_channel':'online'})
        self.assertTrue(any('발송' in b for b in r['blocks']))
    def test_weight_unknown_not_assumed_light(self):
        r=evaluate_product(self.products['M1'],self.ctx,{'max_device_weight_g':100})
        self.assertTrue(any('무게 미확인' in c for c in r['checks']))
    def test_known_weight_exceeds_limit(self):
        r=evaluate_product(self.products['G1'],self.ctx,{'max_device_weight_g':300})
        self.assertEqual(r['status'],'excluded')
    def test_packed_and_unfolded_size_different(self):
        r=evaluate_product(self.products['G1'],self.ctx,{'must_fit_bag':True})
        self.assertIsNone(r['product']['packed_dimensions_mm'])
        self.assertTrue(any('전개' in c for c in r['checks']))
    def test_purpose_filter(self):
        r=shortlist_for_context(self.ctx,'heel_moisturizing')
        self.assertEqual({p['product']['id'] for p in r['candidates']},{'H1'})
    def test_context_inputs_unchanged(self):
        p=deepcopy(self.products['G1']);ctx=deepcopy(self.ctx)
        evaluate_product(p,ctx)
        self.assertEqual(ctx,self.ctx);self.assertEqual(p,self.products['G1'])
    def test_images_have_source_and_unknown_not_substituted(self):
        for p in self.products.values():
            if p['image_url']:self.assertTrue(p['image_source_url'])
        self.assertTrue(all(p['image_url'] and p['image_local_path'] for p in self.products.values()))
    def test_catalog_has_more_distinct_options(self):
        self.assertEqual(len(self.products),5)
        self.assertEqual(len({p['comparison_group'] for p in self.products.values()}),5)


if __name__=='__main__':unittest.main()
