"""Controles de anexos da coleta."""
import base64

import streamlit as st


def render_extra_photos():
    photos = st.session_state.get('thermal_extra_photos', [])
    generation = st.session_state.get('thermal_upload_generation', 0)
    with st.expander(f'Fotos extras ({len(photos)})'):
        with st.form(f'thermal_extra_photos_form_{generation}', clear_on_submit=True, enter_to_submit=False):
            uploads = st.file_uploader(
                'Fotos extras da coleta', type=['jpg', 'jpeg', 'png'], accept_multiple_files=True,
                max_upload_size=5, help='Até 10 fotos e 20 MB no total. Os anexos ficam fora do cálculo térmico.',
            )
            if st.form_submit_button('Anexar fotos') and uploads:
                total = sum(len(base64.b64decode(photo['content'])) for photo in photos)
                if len(photos) + len(uploads) > 10 or total + sum(upload.size for upload in uploads) > 20 * 1024**2:
                    st.error('Anexe até 10 fotos e 20 MB no total.')
                else:
                    st.session_state['thermal_extra_photos'] = photos + [
                        dict(name=upload.name, content=base64.b64encode(upload.getvalue()).decode('ascii'))
                        for upload in uploads
                    ]
                    st.rerun()
        for index, photo in enumerate(photos):
            content = base64.b64decode(photo['content'])
            try:
                st.image(content, caption=photo['name'], width=240)
            except (OSError, ValueError):
                st.warning(f'Não foi possível visualizar {photo["name"]}.')
            if st.button(f'Remover {photo["name"]}', key=f'thermal_remove_extra_photo_{index}'):
                st.session_state['thermal_extra_photos'] = photos[:index] + photos[index + 1:]
                st.rerun()
