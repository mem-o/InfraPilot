"""Headless Tk handlers; preserve widget layout and bind displayed state."""
from copy import deepcopy
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from services.storage import LocalStorage
from services.infra.repository import InfraRepository
from services.infra import schema
from ui.decision_ui import DecisionMakerApp


class Widget:
    def __init__(self): self.values={}
    def config(self,**values): self.values.update(values)
    def winfo_exists(self): return True


class Tree:
    def __init__(self): self.rows={}
    def get_children(self): return list(self.rows)
    def delete(self,ident): del self.rows[ident]
    def insert(self,_parent,_where,values): self.rows[str(len(self.rows))]=values
    def selection(self): return ['0'] if self.rows else []
    def item(self,ident,_attribute): return self.rows[ident]


class DecisionUiTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.storage=LocalStorage(Path(self.temp.name)/'business.db'); self.addCleanup(self.storage.close)
        self.storage.save_inspection({'id':'high','severity_level':'高','severity_score':88,'dominant_label':'crack'})
        self.app=DecisionMakerApp(SimpleNamespace(context=SimpleNamespace(storage=self.storage),
            ui_manager=SimpleNamespace(colors={'muted':'gray','danger':'red','warning':'orange'})))
        self.app.decisionUI=Widget(); self.app.tree=Tree(); self.app.warn_label=Widget()
        self.app.plan_title_label=Widget(); self.app.action_intro=Widget(); self.app.approve_button=Widget()
        self.app._render_trend_chart=lambda *args: None
        # The pre-extraction handler also writes exports; force even RED runs
        # into the disposable test directory.
        from services.dispatch_order import export_dispatch_order
        old_export=patch('ui.decision_ui.export_dispatch_order',
            side_effect=lambda d,p,i: export_dispatch_order(d,p,i,Path(self.temp.name)/'orders'),create=True)
        old_export.start(); self.addCleanup(old_export.stop)
        destination=patch('ui.decision_ui.DEFAULT_DISPATCH_ORDER_DIR',Path(self.temp.name)/'orders',create=True)
        destination.start(); self.addCleanup(destination.stop)
        self.messages=patch('ui.decision_ui.messagebox'); self.box=self.messages.start(); self.addCleanup(self.messages.stop)
        self.box.askyesno.return_value=True

    def test_displayed_snapshot_is_bound_before_click_and_stale_click_refreshes(self):
        repo=InfraRepository(self.storage.db_path); repo.migrate(); self.app.refresh_dashboard()
        self.assertIsNotNone(getattr(self.app,'_plan_snapshot',None),'Tk displayed plans have no bound source snapshot')
        old_hash=self.app._plan_snapshot['target_hash']; self.assertEqual(old_hash,repo.snapshot_hash())
        self.storage.set_setting('risk_threshold',99)
        self.app.decisionApprovePlan()
        self.assertEqual(self.storage.list_decisions(),[])
        self.box.showerror.assert_called_once()
        self.assertNotEqual(self.app._plan_snapshot['target_hash'],old_hash)

    def test_first_dispatch_upgrade_requires_refresh_and_second_confirmation(self):
        self.app.refresh_dashboard()
        with schema.connect(self.storage.db_path) as conn: self.assertEqual(schema.current_version(conn),0)
        self.app.decisionApprovePlan()
        self.assertEqual(self.storage.list_decisions(),[])
        with schema.connect(self.storage.db_path) as conn: self.assertEqual(schema.current_version(conn),schema.VERSION)
        self.assertTrue(list((self.storage.db_path.parent/'backups').glob('*.sqlite3')))
        self.assertFalse(self.app._plan_snapshot['needs_migration'])
        with patch('ui.decision_ui.issue_plan',return_value={'state':'committed','decision':{
             'id':'decision','dispatch_text_path':'temp.txt','dispatch_csv_path':'temp.csv'},'affected_count':1}) as issue:
            self.app.decisionApprovePlan(); issue.assert_called_once()
        self.assertEqual(self.box.askyesno.call_count,2)

    def test_declined_upgrade_keeps_legacy_dashboard_and_database(self):
        self.app.refresh_dashboard(); original=deepcopy(self.app.tree.rows); self.box.askyesno.return_value=False
        self.app.decisionApprovePlan()
        self.assertEqual(self.app.tree.rows,original); self.assertEqual(self.storage.list_decisions(),[])
        with schema.connect(self.storage.db_path) as conn: self.assertEqual(schema.current_version(conn),0)

    def test_declined_formal_dispatch_and_export_retry_reuse_same_bound_operation(self):
        InfraRepository(self.storage.db_path).migrate(); self.app.refresh_dashboard()
        self.box.askyesno.return_value=False
        self.app.decisionApprovePlan(); self.assertEqual(self.storage.list_decisions(),[])
        self.box.askyesno.return_value=True
        with patch('ui.decision_ui.issue_plan',side_effect=OSError('export')) as issue:
            self.app.decisionApprovePlan(); first=issue.call_args
            self.app.decisionApprovePlan(); self.assertEqual(first,issue.call_args)
        self.assertEqual(self.storage.list_decisions(),[])

    def test_existing_tk_layout_chart_and_navigation_bodies_match_baseline(self):
        import ast
        import subprocess
        root=Path(__file__).resolve().parents[1]
        old=subprocess.check_output(['git','show','0d311a424aaf46054aeb7b99d6cf55bf1f569173:ui/decision_ui.py'],cwd=root).decode()
        current=(root/'ui/decision_ui.py').read_text()
        def bodies(source):
            tree=ast.parse(source); cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='DecisionMakerApp')
            return {n.name:ast.dump(n,include_attributes=False) for n in cls.body if isinstance(n,ast.FunctionDef)}
        original,updated=bodies(old),bodies(current)
        for method in ('openDecisionWindow','_build_card','_apply_dynamic_scale','_render_trend_chart',
                       '_get_ui_manager','_close_window','_open_ai_analysis'):
            with self.subTest(method=method): self.assertEqual(updated[method],original[method])

    def test_restart_same_displayed_action_reuses_pending_operation_id(self):
        InfraRepository(self.storage.db_path).migrate(); self.app.refresh_dashboard()
        self.assertTrue(getattr(self.app,'_plan_operation_ids',None),'Tk has no stable operation IDs')
        before=self.app._plan_operation_ids.copy(); self.app.refresh_dashboard()
        self.assertEqual(self.app._plan_operation_ids,before)
