"""Editores utilizáveis desde a abertura, sem aguardar callbacks do navegador."""
from functools import lru_cache, wraps
import streamlit as st

EDITOR_LAYOUT = '''
<style>
[data-testid="stDialog"]:has(.st-key-thermal_editor_surface) > div {
    animation: none !important;
    transition: none !important;
}
[data-testid="stDialog"] [role="dialog"]:has(.st-key-thermal_editor_surface) {
    height: calc(100dvh - 4rem);
    overflow-y: auto;
    transition: none !important;
}
</style>
'''


def editor_dialog(title, *, width='large'):
    """Remonta os componentes a cada abertura, mantendo os reruns do fragmento.

    O wrapper externo só roda ao clicar para abrir; reruns internos executam o
    fragmento registrado pelo Streamlit sem alterar a identidade da abertura.
    Os ajustes persistentes continuam no item da análise, não no canvas antigo.
    """
    def decorate(function):
        @wraps(function)
        def content(*args, **kwargs):
            st.html(EDITOR_LAYOUT)
            with st.container(key='thermal_editor_surface'):
                return function(*args, **kwargs)

        # O próprio Streamlit gerencia o fragmento e o descarta ao fechar/navegar.
        dialog = st.dialog(title, width=width, on_dismiss='rerun')(content)

        @wraps(function)
        def open_editor(*args, **kwargs):
            st.session_state['thermal_editor_generation'] = st.session_state.get('thermal_editor_generation', 0) + 1
            return dialog(*args, **kwargs)

        return open_editor
    return decorate


def editor_widget_key(key):
    return f'{key}_open_{st.session_state.get("thermal_editor_generation", 0)}'

VIEWPORT_JS = '''
export default function({parentElement, setStateValue, data}) {
    const doc = parentElement.ownerDocument;
    const view = doc.defaultView;
    let last = `${data.reported?.width}x${data.reported?.height}`;
    function report() {
        // Durante a edição, só o observador do próprio diálogo deve atualizá-lo.
        if (!doc.querySelector('[data-testid="stDialog"] [role="dialog"]')) {
            const viewport = {width: view.innerWidth, height: view.innerHeight};
            const signature = `${viewport.width}x${viewport.height}`;
            if (signature === last) return;
            last = signature;
            setStateValue('viewport', viewport);
        }
    }
    report();
    view.addEventListener('resize', report);
    return () => view.removeEventListener('resize', report);
}
'''

MEASURE_JS = '''
export default function({parentElement, setStateValue}) {
    const view = parentElement.ownerDocument.defaultView;
    let last = `${view.innerWidth}x${view.innerHeight}`;
    let timer;
    function resized() {
        clearTimeout(timer);
        timer = setTimeout(() => {
            const current = `${view.innerWidth}x${view.innerHeight}`;
            if (current === last) return;
            last = current;
            setStateValue('size', {width: view.innerWidth, height: view.innerHeight});
        }, 150);
    }
    // Nenhuma notificação na abertura: o canvas não depende deste componente.
    view.addEventListener('resize', resized);
    return () => {clearTimeout(timer); view.removeEventListener('resize', resized);};
}
'''


@lru_cache(maxsize=1)
def _viewport_component():
    return st.components.v2.component('mac.thermal-viewport', html='<span></span>', js=VIEWPORT_JS)


def prime_editor_viewport():
    result = _viewport_component()(key='thermal_viewport_probe', height=0,
        data={'reported': st.session_state.get('thermal_editor_viewport')},
        default={'viewport': None}, on_viewport_change=lambda: None)
    if viewport := _valid_viewport(result.get('viewport')):
        st.session_state['thermal_editor_viewport'] = viewport


def _valid_viewport(value):
    try:
        width, height = int(value['width']), int(value['height'])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return dict(width=width, height=height) if width > 0 and height > 0 else None


@lru_cache(maxsize=1)
def _measure_component():
    return st.components.v2.component('mac.thermal-dialog-size', html='<span></span>', js=MEASURE_JS)


def dialog_canvas_limits(key, *, columns=1, toolbar=True):
    cache = st.session_state.setdefault('thermal_dialog_sizes', {})
    cache_key = editor_widget_key(key)
    result = _measure_component()(key=editor_widget_key(f'dialog_size_{key}'), height=0,
                                  default={'size': None}, on_size_change=lambda: None)
    resized = _valid_viewport(result.get('size'))
    if resized:
        st.session_state['thermal_editor_viewport'] = resized
        cache.pop(cache_key, None)
    if cache_key not in cache:
        viewport = _valid_viewport(st.session_state.get('thermal_editor_viewport')) or dict(width=1280, height=800)
        total_width = min(viewport['width'] * .96, 1600) - 96
        width = (total_width - (columns - 1) * 24) / columns
        height = viewport['height'] - 392 - (80 if toolbar else 0)
        cache[cache_key] = (max(40, min(int(width), 1400)), max(40, min(int(height), 650)))
    return cache[cache_key]
