"""No network, installation, user settings, or database writes."""
import unittest,os
from unittest.mock import patch
import run_app
class LauncherTests(unittest.TestCase):
 def test_explicit_settings_are_preserved(self):
  values={'CONTEXT_SOURCE':'live','ACTION_WRITE':'on','OSAKA_PURCHASE_V3':'off','OSAKA_FX_MODE':'live'}
  with patch.dict(os.environ,values,clear=True):
   env=run_app.launch_env();self.assertEqual(env,values)
 def test_missing_settings_are_not_forced(self):
  with patch.dict(os.environ,{},clear=True):self.assertEqual(run_app.launch_env(),{})
 def test_current_interpreter_and_app_path(self):
  import sys
  command=run_app.launch_command()
  self.assertEqual(command[:3],[sys.executable,'-m','streamlit'])
  self.assertEqual(command[-1],str(run_app.ROOT/'streamlit_app.py'))
 def test_project_check_checks_nineteen_products(self):
  self.assertEqual(run_app.project_check(),19)
 def test_no_auto_environment_or_key_copy(self):
  self.assertFalse(hasattr(run_app,'setup_environment'))
  self.assertFalse(hasattr(run_app,'prepare_key_file'))
if __name__=='__main__':unittest.main()
