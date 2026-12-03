"""A página precisa terminar normalmente para limpar os diálogos concluídos."""
from pathlib import Path
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest


class ThermalPageLifecycleTests(unittest.TestCase):
    def test_incomplete_wizard_returns_control_to_streamlit_instead_of_stopping_script(self):
        page = Path(__file__).resolve().parents[1] / 'streamlit/pages/Termografia.py'
        with patch('frontend.streamlit.presentation.thermography_data.load_thermography_athletes', return_value=[]), \
             patch('frontend.streamlit.components.thermography.wizard.render_wizard', return_value=None), \
             patch('frontend.streamlit.components.thermography.save_flow.render_pending_save') as save:
            app = AppTest.from_string(f'''
import runpy
import streamlit as st
runpy.run_path({str(page)!r})
st.caption('Pagina finalizada normalmente')
''').run()
        self.assertFalse(app.exception)
        self.assertIn('Pagina finalizada normalmente', [item.value for item in app.caption])
        save.assert_called_once()
