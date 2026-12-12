"""Emphasize purchase recommendations while keeping the complete answer visible."""
import re
from html import escape
import streamlit as st


def answer_sections(content):
    sections=[]
    pattern=re.compile(r'^\s*(?:[-*]\s*)?(결론|추천 이유|이유|예산|대안|다시 볼 때)\s*[:：]\s*(.*)$')
    for line in str(content).splitlines():
        match=pattern.match(line)
        if match:
            sections.append([match.group(1),match.group(2)])
        elif line.strip() and line.strip().startswith(('이대로 살까요','어떤 상품','어떤 걸')):
            sections.append(['question',line.strip()])
        elif sections:
            sections[-1][1]+='\n'+line
        elif line.strip():
            sections.append(['text',line])
    return sections



def _inline(text):
    # Escape all source HTML; retain basic bold emphasis and visible text.
    lines=[line.strip() for line in str(text).splitlines() if line.strip()]
    safe=escape('\n'.join(lines))
    safe=re.sub(r'\*\*(.+?)\*\*',r'<strong>\1</strong>',safe)
    return safe.replace('\n','<br>')


def compact_purchase_html(content):
    parts=[]
    alternate_heading=False
    regular='margin:0 0 2px 0;padding:0;line-height:1.35;'
    for label,text in answer_sections(content):
        text=text.strip()
        if not text:continue
        if label=='결론':
            parts.append('<div style="margin:0 0 4px 0;padding:0;font-size:1.18rem;'
                         'font-weight:700;line-height:1.25;">결론: '+_inline(text)+'</div>')
        elif label in ('이유','추천 이유'):
            parts.append('<div style="'+regular+'"><strong>추천 이유</strong> · '+_inline(text)+'</div>')
        elif label=='예산':
            parts.append('<div style="'+regular+'"><strong>예산</strong> · '+_inline(text)+'</div>')
        elif label=='대안':
            if not alternate_heading:
                parts.append('<div style="'+regular+'"><strong>다른 선택지</strong></div>')
                alternate_heading=True
            if '—' in text:
                name,reason=text.split('—',1)
                value='<strong>'+_inline(name.strip())+'</strong> — '+_inline(reason.strip())
            else:
                value=_inline(text)
            parts.append('<div style="margin:0 0 2px 0;padding:0 0 0 10px;'
                         'text-indent:-10px;line-height:1.35;">• '+value+'</div>')
        elif label=='다시 볼 때':
            parts.append('<div style="'+regular+'"><strong>다시 확인할 조건</strong> · '+_inline(text)+'</div>')
        else:
            parts.append('<div style="'+regular+'">'+_inline(text)+'</div>')
    return ('<div class="purchase-compact-answer" style="margin:0;padding:0;'
            'font-size:1rem;line-height:1.35;">'+''.join(parts)+'</div>')


def render_chat_content(entry):
    payload=(entry.get('extras') or {}).get('purchase_view')
    content=str(entry.get('content') or '')
    if entry.get('role')!='assistant' or not isinstance(payload,dict):
        st.markdown(content.replace('\n','  \n'))
        return
    # One Markdown element removes the gaps between separate Streamlit blocks.
    # Every style is inline inside this answer; other messages are unaffected.
    st.markdown(compact_purchase_html(content),unsafe_allow_html=True)
