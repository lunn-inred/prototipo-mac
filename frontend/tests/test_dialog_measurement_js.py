"""O diálogo não notifica na abertura e reage somente a resize real."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

from frontend.streamlit.components.thermography.dialog_layout import MEASURE_JS, VIEWPORT_JS

NODE = os.environ.get('MAC_TEST_NODE_BINARY') or shutil.which('node')


@unittest.skipUnless(NODE, 'Node não disponível para os testes opcionais do medidor JavaScript')
class DialogMeasurementScriptTests(unittest.TestCase):
    def check_scenario(self, scenario):
        harness = Path(__file__).parent / 'fixtures/dialog_measurement.cjs'
        script = VIEWPORT_JS if scenario.startswith('page-') else MEASURE_JS
        result = subprocess.run([NODE, str(harness)], input=json.dumps(dict(script=script, scenario=scenario)),
                                text=True, encoding='utf-8', capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_opening_does_not_require_or_emit_a_size_notification(self):
        self.check_scenario('opening')

    def test_same_viewport_does_not_emit_reruns(self):
        self.check_scenario('stable')

    def test_viewport_resize_reports_new_dimensions(self):
        self.check_scenario('resize')

    def test_page_probe_does_not_repeat_known_size_with_different_property_order(self):
        self.check_scenario('page-known')

    def test_page_probe_does_not_interrupt_an_open_dialog(self):
        self.check_scenario('page-dialog')
