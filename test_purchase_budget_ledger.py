import unittest,tempfile,json
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
import db_init
from purchase_budget_ledger import save_decision,sync_purchase_budget

class BudgetLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.patcher=patch.object(db_init,'DB_PATH',Path(self.tmp.name)/'test.db');self.patcher.start();self.addCleanup(self.patcher.stop)
        self.ctx={'trip':{'trip_id':'test-trip','currency':'KRW','budget':800000},'spending':{'trip_spent':121600,'records':[]}}
    def state(self,key='one',amount=4170):
        return {'context_data':deepcopy(self.ctx),'user_decision':{'status':'approved'},'draft_proposal':{
          'purchase_approval_key':key,'decision':'recommend','item':'test','category':'생활용품','budget_check':{'currency':'KRW'},
          'recommended':{'name':'sample','quantity':1,'price':439,'currency':'JPY','total_in_trip_currency':amount}}}
    def test_approved_adds_only_once(self):
        state=self.state();first=save_decision(state);self.assertEqual(save_decision(state),first)
        self.assertEqual(sync_purchase_budget(self.ctx)['spending']['trip_spent'],125770)
        self.assertEqual(self.ctx['spending']['trip_spent'],121600)
    def test_next_context_and_repeated_overlay(self):
        save_decision(self.state());ctx=sync_purchase_budget(self.ctx)
        self.assertEqual(sync_purchase_budget(ctx),ctx)
        save_decision(self.state('two',7505));self.assertEqual(sync_purchase_budget(ctx)['spending']['trip_spent'],133275)
    def test_rejection_does_not_charge(self):
        state=self.state();state['user_decision']['status']='rejected';save_decision(state,'rejected')
        self.assertEqual(sync_purchase_budget(self.ctx),self.ctx)
    def test_hold_does_not_charge(self):
        state=self.state();state['draft_proposal']['decision']='hold';state['draft_proposal']['recommended']=None
        save_decision(state);self.assertEqual(sync_purchase_budget(self.ctx),self.ctx)
    def test_excess_budget_rolls_back(self):
        with self.assertRaises(ValueError):save_decision(self.state(amount=700000))
        self.assertEqual(sync_purchase_budget(self.ctx),self.ctx)
    def test_second_approval_checks_current_balance(self):
        save_decision(self.state('one',600000))
        with self.assertRaises(ValueError):save_decision(self.state('two',100000))
        self.assertEqual(sync_purchase_budget(self.ctx)['spending']['trip_spent'],721600)
    def test_other_trip_is_separate(self):
        save_decision(self.state());other=deepcopy(self.ctx);other['trip']['trip_id']='other'
        self.assertEqual(sync_purchase_budget(other),other)
    def test_missing_values_not_invented(self):
        save_decision(self.state());other=deepcopy(self.ctx);other['spending']={}
        self.assertEqual(sync_purchase_budget(other),other)
    def test_replayed_key_with_changed_amount_rejected(self):
        save_decision(self.state())
        with self.assertRaises(ValueError):save_decision(self.state(amount=9999))
    def test_upstream_included_id_not_counted_twice(self):
        save_decision(self.state());ctx=deepcopy(self.ctx)
        ctx['spending'].update(trip_spent=125770,included_purchase_approval_ids=['one'])
        self.assertEqual(sync_purchase_budget(ctx)['spending']['trip_spent'],125770)

if __name__=='__main__':unittest.main()
