"""Free end-to-end purchase path; model I/O substituted, actual node/view/DB used."""
import io,json,tempfile,types,unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout
from purchase_terminal_test import install_offline_model,initial_context
from purchase_destination_data import attach_destination_catalog,destination,catalog_for
from purchase_candidate_filter import candidate_pool
from purchase_fx import PurchaseFX
import db_init

class DestinationTests(unittest.TestCase):
 def test_catalog_counts_and_no_cross_destination(self):
  for city,n,cur in [('japan',15,'JPY'),('bangkok',4,'THB')]:
   rows=catalog_for(city);self.assertEqual(len(rows),n);self.assertEqual({p['currency'] for p in rows},{cur})
 def test_current_schedule_wins(self):
  ctx={'today':'2026-12-09','trip':{'destination':'일본 오사카'},'trip_schedule':[{'date':'2026-12-09','events':[{'title':'방콕 왕궁 관람'}]},{'date':'2026-12-10','events':[{'title':'오사카 귀환'}]}]}
  self.assertEqual(destination(ctx),('bangkok','current_day_schedule'))
 def test_trip_fallback(self):
  self.assertEqual(destination({'trip':{'destination':'태국 방콕'}})[0],'bangkok')
 def test_future_day_is_not_current(self):
  ctx={'today':'2026-12-09','trip':{'destination':'오사카'},'trip_schedule':[{'date':'2026-12-10','events':[{'title':'방콕'}]}]}
  self.assertEqual(destination(ctx)[0],'japan')
 def test_unknown_does_not_inject_japan(self):
  c=attach_destination_catalog({'trip':{'destination':'파리'},'products':[{'id':'paris'}]})
  self.assertEqual(c['products'],[{'id':'paris'}])
 def test_preserves_schedule_and_financial_context(self):
  ctx={'trip':{'destination':'방콕','budget':23456,'currency':'THB'},'spending':{'trip_spent':789,'records':[{'x':1}]},'weather':{'x':1},'calendar_events':[{'title':'쇼핑'}],'biometrics':{'fatigue':2}}
  before=deepcopy(ctx);out=attach_destination_catalog(ctx)
  self.assertEqual(ctx,before)
  for k in before:self.assertEqual(out[k],before[k])
 def test_nineteen_local_images(self):
  from purchase_view import image_source
  from PIL import Image
  for p in catalog_for('japan')+catalog_for('bangkok'):
   source=image_source(p);self.assertTrue(Path(source).is_file());Image.open(source).verify()

class RuntimeTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  p=patch.object(db_init,'DB_PATH',Path(self.tmp.name)/'test.db');p.start();self.addCleanup(p.stop)
  self.config=install_offline_model()
  import purchase_nodes
  self.node=purchase_nodes;self.node.llm_small=self.config.llm_small;self.node.llm_large=self.config.llm_large
 def query(self,text,city='bangkok',ctx=None):
  ctx=ctx or initial_context(city)
  for m in [self.config.llm_small,self.config.llm_large]:m.message=text;m.products=attach_destination_catalog(ctx)['products']
  s={'request_type':'purchase_consultation','messages':[types.SimpleNamespace(type='human',content=text)],'context_data':deepcopy(ctx)}
  with redirect_stdout(io.StringIO()):s.update(self.node.purchase_advisor_node(s))
  return s
 def test_bangkok_four_explicit_purposes(self):
  for text,group in [('시원한 쿨링 미스트를 사고 싶어','heat_cooling_mist'),('선크림 추천해줘','heat_sunscreen'),('땀 닦을 물티슈 추천해줘','heat_wipes'),('목말라 생수 추천해줘','heat_water')]:
   with self.subTest(text=text):
    s=self.query(text);p=s['draft_proposal'];self.assertEqual(p['decision'],'recommend')
    self.assertEqual({c['comparison_group'] for c in p['candidates']},{group})
    self.assertEqual(len(p['final_recommendations']),1)
    self.assertEqual(p['recommended']['quantity'],1)
 def test_broad_heat_two(self):
  p=self.query('너무 더워 땀이 나. 오후에도 야외 관광이 있어. 뭘 사야 돼?')['draft_proposal']
  self.assertEqual(p['decision'],'recommend');self.assertEqual(len(p['final_recommendations']),2)
  self.assertTrue(all(c['currency']=='THB' for c in p['candidates']))
 def test_water_is_one_bottle_not_550(self):
  p=self.query('마실 물이 없어. 생수 추천해줘')['draft_proposal']
  self.assertEqual(p['recommended']['unit_count'],1);self.assertEqual(p['recommended']['total_price'],7)
 def test_wipes_is_one_pack_not_twenty_packs(self):
  p=self.query('땀 닦을 물티슈 추천')['draft_proposal']
  self.assertEqual(p['recommended']['unit_count'],20);self.assertEqual(p['recommended']['quantity'],1);self.assertEqual(p['recommended']['total_price'],39)
 def test_japan_care_rain_battery(self):
  for text,prefix in [('다리가 아파. 구매 추천해줘',''),('비가 오는데 우산 추천해줘','rain_'),('배터리 C 타입인데 뭐 사야 돼?','battery_')]:
   p=self.query(text,'japan')['draft_proposal'];self.assertEqual(p['decision'],'recommend');self.assertTrue(p['final_recommendations'])
   self.assertTrue(all(c['currency']=='JPY' for c in p['candidates']))
   if prefix:self.assertTrue(all(c['comparison_group'].startswith(prefix) for c in p['candidates']))
 def test_bridge_uses_bangkok(self):
  from purchase_filter_bridge import install_purchase_filter
  install_purchase_filter()
  p=self.query('선크림 추천해줘')['draft_proposal'];self.assertEqual(p['recommended']['currency'],'THB')
 def test_demo_scene_can_be_bangkok(self):
  ctx=initial_context('bangkok');ctx['demo_scene']='day2_evening'
  self.assertEqual(self.query('생수 추천',ctx=ctx)['draft_proposal']['recommended']['currency'],'THB')
 def test_fx_approval_next_consultation_and_idempotence(self):
  calls=[]
  def fetch(base,quote):calls.append((base,quote));return {'base':base,'quote':quote,'rate':40,'date':'2026-12-01'}
  ctx=initial_context('bangkok');ctx['trip'].update(currency='KRW',budget=800000);ctx['spending']['trip_spent']=121600
  with patch.object(PurchaseFX,'_fetch',staticmethod(fetch)):s=self.query('목말라 생수 추천',ctx=ctx)
  rec=s['draft_proposal']['recommended'];self.assertEqual(rec['total_in_trip_currency'],280);self.assertEqual(len(calls),1)
  s['user_decision']={'status':'approved'};self.node.save_purchase_decision(s);self.node.save_purchase_decision(s)
  from purchase_budget_ledger import sync_purchase_budget
  refreshed=sync_purchase_budget(s['context_data']);self.assertEqual(refreshed['spending']['trip_spent'],121880)
  with patch.object(PurchaseFX,'_fetch',staticmethod(fetch)):n=self.query('물티슈 추천',ctx=refreshed)
  self.assertEqual(n['draft_proposal']['budget_check']['remaining'],678120)
  conn=db_init.get_connection();stored=json.loads(conn.execute('SELECT recommended FROM purchase_decisions').fetchone()[0]);conn.close()
  self.assertEqual(stored['fx_snapshot']['rate'],'40')
 def test_fx_failure_is_hold(self):
  ctx=initial_context('bangkok');ctx['trip']['currency']='KRW'
  with patch.object(PurchaseFX,'_fetch',side_effect=OSError('offline')):s=self.query('선크림 추천',ctx=ctx)
  self.assertEqual(s['draft_proposal']['decision'],'hold');self.assertIsNone(s['draft_proposal']['recommended'])
 def test_thb_budget_never_fetches(self):
  with patch.object(PurchaseFX,'_fetch',side_effect=AssertionError('unneeded')):s=self.query('생수 추천')
  self.assertEqual(s['draft_proposal']['recommended']['total_in_trip_currency'],7)
 def test_view_and_purpose_browser(self):
  from purchase_view import purchase_view_data,image_source
  from osaka_context_products import shortlist_for_context
  s=self.query('선크림 추천');v=purchase_view_data(s)
  self.assertEqual(len(v['final_cards']),1);self.assertTrue(Path(image_source(v['final_cards'][0]['product'])).is_file())
  report=shortlist_for_context(s['context_data'],'heat_wipes')
  self.assertEqual(len(report['candidates']),1);self.assertEqual(report['candidates'][0]['product']['currency'],'THB')
if __name__=='__main__':unittest.main()
