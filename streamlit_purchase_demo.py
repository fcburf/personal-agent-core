"""Free purchase-panel check. Runs real purchase code with mock model I/O."""
import types,sys
import streamlit as st
from purchase_terminal_test import install_offline_model,initial_context
st.set_page_config(page_title='구매 상담 화면 테스트',layout='centered')
st.title('구매 상담 화면 테스트')
st.caption('일정·예산은 가상 입력입니다. 실제 구매 코드와 화면을 실행하며 AI 순위만 모의 응답입니다. 구매 확정·DB 저장은 하지 않습니다.')
city=st.selectbox('테스트 여행지',['japan','bangkok'],format_func=lambda x:'일본 오사카' if x=='japan' else '태국 방콕')
message=st.text_input('구매 요청을 직접 입력하세요',placeholder='예: 선크림 추천해줘 / 비가 오는데 우산 추천해줘')
if st.button('구매 화면 테스트',disabled=not message.strip()):
    previous_config=sys.modules.get('config')
    config=install_offline_model()
    import purchase_nodes
    purchase_nodes.llm_small=config.llm_small;purchase_nodes.llm_large=config.llm_large
    ctx=initial_context(city)
    for model in (config.llm_small,config.llm_large):model.message=message;model.products=ctx['products']
    state={'request_type':'purchase_consultation','context_data':ctx,
           'messages':[types.SimpleNamespace(type='human',content=message)]}
    state.update(purchase_nodes.purchase_advisor_node(state))
    if previous_config is None:sys.modules.pop('config',None)
    else:sys.modules['config']=previous_config
    from purchase_view import purchase_view_data
    st.session_state['free_purchase_payload']=purchase_view_data(state)
if st.session_state.get('free_purchase_payload'):
    from purchase_streamlit import render_purchase_panel
    render_purchase_panel(st.session_state['free_purchase_payload'],'standalone')
