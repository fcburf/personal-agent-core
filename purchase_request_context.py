"""Retain purchase purpose for short compatibility replies, without editing the shared router."""
from copy import deepcopy
import re
from purchase_candidate_filter import classify_request
from purchase_battery_conditions import battery_preferences


def prepare_purchase_request(state,context):
    from state import get_last_user_message
    ctx=deepcopy(context);raw=get_last_user_message(state)
    info=classify_request(raw)
    previous=(ctx.get('purchase_followup') or {}).get('request_text') or (state.get('draft_proposal') or {}).get('purchase_request_text')
    previous_battery=bool(previous and any(str(g).startswith('battery_') for g in classify_request(previous)['groups']))
    condition_reply=bool(re.search(r'usb[\s-]*c|c\s*타입|타입\s*c|type[\s-]*c|라이트닝|lightning|아이폰\s*\d+|iphone\s*\d+|콘센트|케이블|qi2|맥세이프',str(raw),re.I))
    substantive=bool(info['recognized'] and (info['groups'] or info['purposes']))
    if previous_battery and condition_reply and not substantive:
        message=str(previous)+'\n추가 조건: '+str(raw)
    elif condition_reply and not substantive and re.search(r'usb[\s-]*c|c\s*타입|타입\s*c|type[\s-]*c|라이트닝|lightning',str(raw),re.I):
        message='휴대폰 배터리 충전용품 추천. '+str(raw)
    else:message=raw
    current=classify_request(message)
    if any(str(g).startswith('battery_') for g in current['groups']):
        ctx['purchase_preferences']=battery_preferences(message,ctx)
        ctx['purchase_followup']={'request_text':message,'raw_last_input':raw,'purpose':'battery'}
    else:
        # A new explicit purpose replaces the old battery context.
        ctx.pop('purchase_followup',None)
    return ctx,message
