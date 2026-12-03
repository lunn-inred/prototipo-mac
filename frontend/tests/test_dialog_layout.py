import unittest
from unittest.mock import Mock, patch
from frontend.streamlit.components.thermography.dialog_layout import dialog_canvas_limits, editor_dialog, editor_widget_key, prime_editor_viewport
import streamlit as st


class DialogLayoutTests(unittest.TestCase):
    def setUp(self):
        session = patch('frontend.streamlit.components.thermography.dialog_layout.st.session_state', {})
        session.start()
        self.addCleanup(session.stop)

    def test_dialog_uses_standard_lifecycle_without_silently_emptying_content(self):
        fragments, calls = [], []
        def decorate(function):
            fragments.append(function)
            return function
        with patch('frontend.streamlit.components.thermography.dialog_layout.st.dialog',
                   side_effect=lambda *args, **kwargs: decorate) as dialog, \
             patch('frontend.streamlit.components.thermography.dialog_layout.st.html'):
            @editor_dialog('Regiões')
            def regions(value):
                calls.append(value)
            st.session_state['thermal_step'] = 2
            regions('first')
            fragments[0]('resumed')
            self.assertEqual(calls, ['first', 'resumed'])
            regions('second')
            st.session_state.pop('thermal_editor_generation')
            fragments[0]('still visible')
            self.assertEqual(calls, ['first', 'resumed', 'second', 'still visible'])
            self.assertEqual(len(fragments), 1)
            self.assertEqual(dialog.call_args.kwargs['on_dismiss'], 'rerun')

    def test_new_open_remounts_canvas_but_fragment_rerun_keeps_identity_and_draft(self):
        st.session_state['thermography_items'] = {'front': {'cuts': [40, 60, 85]}}
        keys = []
        with patch('frontend.streamlit.components.thermography.dialog_layout.st.dialog',
                   side_effect=lambda *args, **kwargs: lambda function: function):
            @editor_dialog('Regiões')
            def regions():
                keys.append(editor_widget_key('regions'))
            @editor_dialog('Máscara')
            def mask():
                keys.append(editor_widget_key('mask'))
            regions()
            regions.__wrapped__()  # Rerun interno do fragmento, sem nova abertura.
            self.assertEqual(keys[0], keys[1])
            mask()
            regions()
        self.assertNotEqual(keys[0], keys[-1])
        self.assertEqual(st.session_state['thermography_items']['front']['cuts'], [40, 60, 85])

    @patch('frontend.streamlit.components.thermography.dialog_layout._measure_component')
    def test_new_open_uses_current_viewport_without_waiting(self, component):
        render = Mock(return_value={'size': None})
        component.return_value = render
        st.session_state['thermal_editor_viewport'] = dict(width=1600, height=1000)
        st.session_state['thermal_editor_generation'] = 1
        large = dialog_canvas_limits('parts')
        st.session_state['thermal_editor_viewport'] = dict(width=900, height=700)
        st.session_state['thermal_editor_generation'] = 3
        small = dialog_canvas_limits('parts')
        self.assertLess(small[0], large[0])
        self.assertLess(small[1], large[1])
        self.assertNotEqual(render.call_args_list[0].kwargs['key'], render.call_args_list[1].kwargs['key'])

    @patch('frontend.streamlit.components.thermography.dialog_layout._measure_component')
    def test_uses_browser_measurement_and_reserves_toolbar_space(self, component):
        render = Mock(return_value={'size': None})
        component.return_value = render
        st.session_state['thermal_editor_viewport'] = dict(width=1600, height=1000)
        one = dialog_canvas_limits('one', toolbar=False)
        two = dialog_canvas_limits('two', columns=2, toolbar=False)
        tools = dialog_canvas_limits('tools', toolbar=True)
        self.assertLess(two[0], one[0])
        self.assertEqual(one[1], two[1])
        self.assertLess(tools[1], one[1])

    @patch('frontend.streamlit.components.thermography.dialog_layout._measure_component')
    def test_reopening_uses_last_measurement_without_small_fallback(self, component):
        render = Mock(side_effect=[{'size': {'width': 1024, 'height': 720}}, {'size': None}])
        component.return_value = render
        first = dialog_canvas_limits('reopen')
        self.assertEqual(dialog_canvas_limits('reopen'), first)
        self.assertEqual(st.session_state['thermal_editor_viewport'], dict(width=1024, height=720))

    @patch('frontend.streamlit.components.thermography.dialog_layout._measure_component')
    def test_short_viewport_is_not_forced_to_large_canvas(self, component):
        component.return_value = Mock(return_value={'size': {'width': 290, 'height': 85}})
        width, height = dialog_canvas_limits('parts', toolbar=False)
        self.assertLessEqual(width, 290)
        self.assertEqual(height, 40)

    @patch('frontend.streamlit.components.thermography.dialog_layout._measure_component')
    def test_first_open_remains_usable_when_component_never_reports(self, component):
        render = Mock(side_effect=[{'size': None}, {'size': {'width': 3000, 'height': 1800}}])
        component.return_value = render
        width, height = dialog_canvas_limits('initial', toolbar=False)
        self.assertGreater(width, 900)
        self.assertGreater(height, 300)
        self.assertEqual(dialog_canvas_limits('large'), (1400, 650))

    @patch('frontend.streamlit.components.thermography.dialog_layout._viewport_component')
    def test_viewport_is_captured_before_opening_editor(self, component):
        component.return_value = Mock(return_value={'viewport': dict(width=1600, height=1000)})
        prime_editor_viewport()
        self.assertEqual(st.session_state['thermal_editor_viewport'], dict(width=1600, height=1000))
