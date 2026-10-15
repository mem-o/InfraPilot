"""T5 quantity, quote, budget and immutable-basis gates. Temp DBs only."""
import importlib
import importlib.util
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from services.infra.repository import InfraRepository
from infra_maintenance_fixtures import load_physical, catalog


class MaintenanceProposalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.repo=InfraRepository(Path(self.temp.name)/'business.db'); self.repo.migrate()
        self.assessments,self.forecasts=load_physical(self.repo)

    def api(self):
        self.assertIsNotNone(importlib.util.find_spec('services.infra.maintenance'), 'pure maintenance proposal feature is missing')
        return importlib.import_module('services.infra.maintenance')

    def propose(self, **changes):
        args={'forecasts':self.forecasts,'budget':2000,'cost_catalog':catalog()}; args.update(changes)
        return self.api().propose_maintenance(self.assessments,**args)[0]

    def test_physical_quantity_times_explicit_quote_and_all_bases(self):
        before=self.repo.snapshot_hash(); candidate=self.propose()
        self.assertEqual(candidate.cost,1020)
        self.assertEqual(candidate.currency,'CNY')
        self.assertEqual({a['action']:(a['quantity'],a['quantity_unit'],a['unit_price'],a['estimated_cost']) for a in candidate.actions},
          {'crack_sealing':(12,'m',40,480),'local_patching':(3,'m2',180,540)})
        self.assertEqual(set(candidate.assessment_ids),{a.id for a in self.assessments})
        self.assertEqual(set(candidate.forecast_ids),{f.id for f in self.forecasts})
        self.assertEqual(self.repo.snapshot_hash(),before)
        self.assertEqual(candidate.budget_status,'sufficient')
        self.assertIn('simulated',candidate.cost_basis)
        self.assertIn('unknown',candidate.effect_basis)
        self.assertFalse(any('risk_reduction' in a for a in candidate.actions))

    def test_unknown_quote_never_zero_or_false_precision(self):
        quotes=catalog(); del quotes['quotes']['pothole']; candidate=self.propose(cost_catalog=quotes)
        self.assertIsNone(candidate.cost); self.assertEqual(candidate.budget_status,'unknown_cost')
        pending=next(a for a in candidate.actions if a['label']=='pothole')
        self.assertIsNone(pending['unit_price']); self.assertIsNone(pending['estimated_cost'])
        self.assertEqual(pending['cost_basis'],'awaiting_quote')

    def test_budget_shortfall_does_not_shrink_quantity_or_claim_benefit(self):
        candidate=self.propose(budget=100)
        self.assertEqual((candidate.cost,candidate.budget_status),(1020,'insufficient'))
        self.assertEqual(sum(a['quantity'] for a in candidate.actions),15)
        self.assertIn('unknown',candidate.effect_basis)

    def test_quote_unit_currency_source_date_and_number_must_be_explicit(self):
        for field,value in [('quantity_unit','m2'),('unit_price',float('nan')),('source',''),
                            ('quoted_at','2025-01-01'),('currency','USD'),('simulated','true')]:
            quotes=catalog(); quotes['quotes']['longitudinal'][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError): self.propose(cost_catalog=quotes)
        for budget in (True,-1,float('inf'),'2000'):
            with self.subTest(budget=budget),self.assertRaises(ValueError): self.propose(budget=budget)

    def test_nested_inputs_detached_and_repeatable(self):
        quotes=catalog(); candidate=self.propose(cost_catalog=quotes); original=candidate.to_dict()
        quotes['quotes']['longitudinal']['unit_price']=999
        self.assertEqual(candidate.to_dict(),original)
        self.assertEqual(candidate,self.propose())

    def test_no_detector_severity_or_iri_to_distress_quantity(self):
        partial=replace(self.assessments[0],status='insufficient_data',metrics={'PCI':{'status':'insufficient_data'}})
        candidates=self.api().propose_maintenance([partial],forecasts=self.forecasts,budget=2000,cost_catalog=catalog())
        self.assertEqual(candidates,[])

    def test_old_and_new_surveys_are_not_double_counted(self):
        from services.infra.assessment import assess_condition
        older=assess_condition(self.repo,'c',as_of='2024-12-31T00:00:00Z',standard_id='JTG 5210-2018',metrics=['PCI'])
        candidate=self.api().propose_maintenance([older,*self.assessments],forecasts=[],budget=2000,cost_catalog=catalog())[0]
        self.assertEqual(candidate.cost,1020)
        self.assertTrue(all('i2025' in a['observation_ids'][0] for a in candidate.actions))
        self.assertIn(older.id,candidate.assessment_ids)
