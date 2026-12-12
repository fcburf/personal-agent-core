"""Offline purchase-only checks. No credentials, DB writes or API calls."""
from pathlib import Path
from copy import deepcopy
import json,sys,types,contextlib,io,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent

class PurchaseConnectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.care=json.loads((ROOT/'osaka_care_products.json').read_text(encoding='utf-8'))
        from purchase_catalog_data import attach_purchase_catalog
        cls.context=attach_purchase_catalog({'products':cls.care,'today':'2026-12-09','now':'12:00',
            'demo_scene':'day2_morning','trip':{'currency':'KRW','budget':800000},
            'spending':{'trip_spent':121600,'records':[]},
            'trip_schedule':[{'date':'2026-12-09','events':[{'walking_level':'많음'}]}]})

    def test_catalogue_and_images(self):
        from purchase_catalog_data import attach_purchase_catalog
        ctx=self.context
        self.assertEqual(len(ctx['products']),33)
        self.assertEqual(len({p['id'] for p in ctx['products']}),33)
        for p in ctx['products']:self.assertTrue((ROOT/p['image_local_path']).is_file())
        self.assertEqual(attach_purchase_catalog(ctx),ctx)
        failed=attach_purchase_catalog({'products':self.care,'purchase_data_detail':{'fx':{'ok':False}}})
        self.assertEqual(failed['products'],[])

    def test_purpose_and_battery_constraints(self):
        from purchase_candidate_filter import candidate_pool,MASSAGE_GROUPS
        from purchase_battery_conditions import apply_battery_conditions
        ctx=self.context
        for message,expected in [
            ('USB-C 폰 배터리가 부족해. 콘센트 없어',{'OSAKA_BATTERY_B02','OSAKA_BATTERY_B04','OSAKA_BATTERY_B05'}),
            ('아이폰 14 배터리가 없어',{'OSAKA_BATTERY_B03'}),
            ('USB-C 충전기 추천. 콘센트가 있어 케이블은 있어',{'OSAKA_BATTERY_B09','OSAKA_BATTERY_B10'}),
            ('USB-C 충전기 추천. 콘센트 없어',set()),
            ('배터리가 부족해',set()),
            ('USB-C 무선충전 보조배터리 qi2 호환',{'OSAKA_BATTERY_B06'}),
        ]:
            with self.subTest(message=message):
                rows=apply_battery_conditions(candidate_pool(message,ctx['products']),message,ctx)
                self.assertEqual({p['id'] for p in rows if not p.get('purchase_blocks')},expected)
        groups={p['comparison_group'] for p in candidate_pool('비가 오는데 마사지를 받고 싶어',ctx['products'])}
        self.assertEqual(groups,MASSAGE_GROUPS)
        prefs={'purchase_preferences':{'phone_connector':'USB-C','charged_source_available':True,'source_connector':'USB-C'}}
        rows=apply_battery_conditions(candidate_pool('케이블만 추천해줘',ctx['products']),'케이블만 추천해줘',prefs)
        self.assertEqual({p['id'] for p in rows if not p['purchase_blocks']},{'OSAKA_BATTERY_B11','OSAKA_BATTERY_B12'})

    def test_real_purchase_node_and_image_cards(self):
        # Model I/O is mocked. The actual node/filter/bridge/view/panel code is executed.
        class FakeLLM:
            chosen='A'
            def with_structured_output(self,schema):self.schema=schema;return self
            def invoke(self,prompt):
                if self.schema.__name__=='PurchaseIntent':
                    return self.schema(item='비교 품목',category='건강·위생',purchase_context='사용자 요청',
                        relevant_product_ids=['A'],usage_driver='walking_days',is_urgent_need=False)
                return self.schema(chosen_id=self.chosen,ranked_product_ids=[self.chosen],daily_usage=2,
                    daily_usage_basis='시연 가정',criteria=[],candidate_notes=[])
        config=types.ModuleType('config');config.llm_small=FakeLLM();config.llm_large=FakeLLM()
        messages=types.ModuleType('langchain_core.messages');messages.BaseMessage=type('BaseMessage',(),{})
        lc=types.ModuleType('langchain_core');lc.messages=messages
        with patch.dict(sys.modules,{'config':config,'langchain_core':lc,'langchain_core.messages':messages}):
            import purchase_nodes as node
            from purchase_filter_bridge import install_purchase_filter
            install_purchase_filter()
            from purchase_view import purchase_view_data,image_source
            scenarios=[
                ('다리가 아파. 구매 상품 추천해줘','M2',2),
                ('마사지를 받고 싶어','G1',2),
                ('보습하고 싶어','H1',1),
                ('비가 와 우산 추천해줘','OSAKA_RAIN_R01',2),
                ('젖은 우산을 넣고 싶어','OSAKA_RAIN_R12',1),
                ('USB-C 폰 배터리가 부족해. 콘센트 없어','OSAKA_BATTERY_B02',2),
                ('아이폰 14 배터리가 없어','OSAKA_BATTERY_B03',1),
                ('USB-C 충전기 추천. 콘센트가 있어 케이블은 있어','OSAKA_BATTERY_B09',2),
                ('USB-C 충전기 추천. 콘센트 없어','OSAKA_BATTERY_B09',0),
                ('배터리가 부족해','OSAKA_BATTERY_B02',0),
            ]
            for text,chosen,count in scenarios:
                with self.subTest(text=text):
                    config.llm_large.chosen=chosen
                    state={'request_type':'purchase_consultation','messages':[types.SimpleNamespace(type='human',content=text)],'context_data':deepcopy(self.context)}
                    before=deepcopy(state['context_data'])
                    with contextlib.redirect_stdout(io.StringIO()):result=node.purchase_advisor_node(state)
                    prop=result['draft_proposal'];ctx=result['context_data']
                    self.assertEqual(ctx['trip'],before['trip']);self.assertEqual(ctx['spending'],before['spending'])
                    self.assertEqual(ctx['trip_schedule'],before['trip_schedule'])
                    self.assertEqual(len(prop['final_recommendations']),count)
                    self.assertEqual(len(ctx['purchase_data_detail']['catalog_products']),33)
                    payload=purchase_view_data(dict(state,context_data=ctx,draft_proposal=prop))
                    self.assertEqual(len(payload['final_cards']),count)
                    self.assertTrue(all(image_source(row['product']) for row in payload['final_cards']))
                    if text.startswith(('USB-C','아이폰')):
                        self.assertTrue(all(p['quantity']==1 for p in prop['final_recommendations']))
                    events=[]
                    class Surface:
                        def __enter__(self):return self
                        def __exit__(self,*a):return False
                        def __getattr__(self,name):
                            def call(*a,**kw):
                                events.append(name)
                                if name=='columns':return [Surface() for _ in range(a[0] if isinstance(a[0],int) else len(a[0]))]
                                return Surface()
                            return call
                    with patch.dict(sys.modules,{'streamlit':Surface()}):
                        import purchase_streamlit
                        with patch.object(purchase_streamlit,'render_browser',lambda *a,**kw:None):
                            purchase_streamlit.render_purchase_panel(payload,'offline')
                    self.assertEqual(events.count('image'),count)

if __name__=='__main__':unittest.main(verbosity=2)
