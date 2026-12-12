"""Interactive offline purchase test. Copy next to the current streamlit_app.py.
Uses real purchase modules; substitutes model I/O. Never starts the shared graph/UI.
"""
import argparse
from copy import deepcopy
from datetime import date,timedelta
import io,json,os,socket,sys,types,tempfile,uuid
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent


def install_offline_model():
    from purchase_candidate_filter import candidate_pool
    class OfflineModel:
        message=''
        products=[]
        def with_structured_output(self,schema):self.schema=schema;return self
        def invoke(self,prompt):
            if self.schema.__name__=='PurchaseIntent':
                marker='[사용자 메시지]\n'
                message=prompt.split(marker,1)[1].split('\n\n[비교할 수 있는 상품 목록]',1)[0]
                pool=candidate_pool(message,self.products)
                category=pool[0].get('category','기타') if pool else '기타'
                groups={p.get('comparison_group') for p in pool}
                driver='walking_days' if 'cooling_sheet' in groups else 'one_time'
                return self.schema(item='오프라인 상품 비교',category=category,purchase_context=message,
                    relevant_product_ids=[p['id'] for p in pool],usage_driver=driver,is_urgent_need=False)
            # The real node builds this candidate table and calculates prices/quantities.
            marker='[후보 표]\n'
            start=prompt.index(marker)+len(marker)
            rows=json.JSONDecoder().raw_decode(prompt[start:].lstrip())[0]
            rows=[r for r in rows if r.get('selectable') and r.get('within_budget') is not False]
            currencies={r.get('currency') for r in rows}
            comparable=len(currencies)<=1 or all(isinstance(r.get('total_in_trip_currency'),(float,int)) for r in rows)
            def rank(r):
                total=r.get('total_in_trip_currency')
                if total is None:total=r.get('total_price',0)
                return (bool(r.get('overbuy')),total if comparable else 0,str(r['id']))
            rows.sort(key=rank)
            ids=[r['id'] for r in rows]
            return self.schema(chosen_id=ids[0] if ids else None,ranked_product_ids=ids,
                daily_usage=2,daily_usage_basis='오프라인 시연 가정: 하루 2개',
                criteria=['규칙 기반 모의 순위: 과다 구매 여부·비교 가능한 총액'],
                candidate_notes=[{'id':r['id'],'note':'오프라인 모의 후보. 실제 AI의 적합도 평가가 아님.'} for r in rows])
    config=types.ModuleType('config');config.llm_small=OfflineModel();config.llm_large=OfflineModel()
    sys.modules['config']=config
    # Use installed LangChain when present; only stub it in a minimal CLI environment.
    try:
        import langchain_core.messages
    except ImportError:
        messages=types.ModuleType('langchain_core.messages');messages.BaseMessage=type('BaseMessage',(),{})
        lc=types.ModuleType('langchain_core');lc.messages=messages
        sys.modules['langchain_core']=lc;sys.modules['langchain_core.messages']=messages
    return config


def initial_context(destination="japan"):
    from purchase_catalog_data import attach_purchase_catalog
    from osaka_purchase_data import get_fx
    today=date.today()
    care=json.loads((ROOT/'osaka_care_products.json').read_text(encoding='utf-8'))
    # Explicit test fixture, not a calendar read or the lead's live context collector.
    ctx={'today':today.isoformat(),'now':'12:00',
         'trip':{'trip_id':'offline-'+uuid.uuid4().hex,'destination':'일본 여행 오프라인 테스트','currency':'KRW','budget':800000},
         'spending':{'trip_spent':121600,'records':[]},'products':care,
         'trip_schedule':[{'date':(today+timedelta(days=i)).isoformat(),
                           'events':[{'walking_level':'많음','title':'테스트용 도보 일정'}]} for i in range(2)],
         'purchase_data_detail':{'fx':get_fx('demo'),'catalog_products':care},
         'purchase_preferences':{}}
    if destination=='bangkok':
        ctx['trip'].update(destination='태국 방콕',currency='THB',budget=20000)
        ctx['spending']['trip_spent']=3500
    return attach_purchase_catalog(ctx,force=True)


def run_query(node,config,ctx,text,verbose=False):
    for model in [config.llm_small,config.llm_large]:model.message=text;model.products=ctx['products']
    state={'request_type':'purchase_consultation',
           'messages':[types.SimpleNamespace(type='human',content=text)],'context_data':deepcopy(ctx)}
    before=deepcopy(ctx)
    capture=io.StringIO()
    # Fail closed on an accidental request. The normal graph/config/.env are not imported.
    with (patch('urllib.request.urlopen',side_effect=RuntimeError('오프라인 테스트: 네트워크 호출 차단')),
         patch.object(socket,'create_connection',side_effect=RuntimeError('오프라인 테스트: 네트워크 호출 차단')),
         redirect_stdout(capture)):
        result=node.purchase_advisor_node(state)
    if verbose:print(capture.getvalue())
    assert ctx==before,'입력 context가 바뀌었습니다.'
    return result


def display(result):
    p=result['draft_proposal'];ctx=result['context_data']
    b=p.get('budget_check') or {}
    print('\n'+'='*52)
    print('결과:', '추천 후보' if p.get('decision')=='recommend' else '보류·확인 필요')
    print('남은 예산:',f"{b['remaining']:,.0f} {b.get('currency','')}" if b.get('remaining') is not None else '미확인')
    items=p.get('final_recommendations') or []
    from purchase_view import image_source
    for i,item in enumerate(items,1):
        product=next((r for r in ctx['purchase_data_detail']['catalog_products'] if r['id']==item['id']),item)
        print(f"\n{i}. {item['name']} / {item.get('quantity',1)}개")
        print(f"   총액: {item.get('total_price',item['price']):,.0f} {item.get('currency','')}")
        print('   분류:',item.get('recommendation_category',item.get('comparison_group','')))
        print('   이미지 파일:',image_source(product) or '없음')
        for check in item.get('purchase_checks') or []:print('   확인:',check)
    for reason in p.get('hold_reasons') or []:print('확인 필요:',reason)
    for reason in p.get('evidence') or []:
        if not reason.startswith('products['):print('근거:',reason)
    if p.get('quantity_basis'):print('수량:',p['quantity_basis'])
    selection=p.get('recommendation_selection') or {};print('선택 방식:',selection.get('mode'))
    print('※ AI 문장 이해/최종 답변·Critic·승인·실제 화면 배치는 검사하지 않습니다.')
    print('='*52+'\n')


def _main():
    parser=argparse.ArgumentParser(description='API 없는 터미널 구매 입력 테스트')
    parser.add_argument('--destination',choices=['japan','bangkok'],default='japan',help='오프라인 시연 여행지')
    parser.add_argument('--once',help='한 문장을 테스트하고 종료')
    parser.add_argument('--verbose',action='store_true',help='구매 노드 내부 로그 표시')
    args=parser.parse_args()
    required=['purchase_catalog_data.py','purchase_battery_conditions.py','purchase_request_context.py','purchase_nodes.py',
              'osaka_care_products.json','rain_products.json','battery_products.json']
    missing=[name for name in required if not (ROOT/name).is_file()]
    if missing:
        print('현재 streamlit_app.py가 있는 수정본 프로젝트 폴더에 이 파일을 넣어 주세요.')
        print('같은 폴더에 없는 파일:',', '.join(missing));return 1
    try:
        config=install_offline_model()
        import purchase_nodes as node
        ctx=initial_context(args.destination)
    except ModuleNotFoundError as e:
        print('기존 앱을 실행하던 Python 환경에서 실행해 주세요. 빠진 모듈:',e.name);return 1
    print('무료 오프라인 구매 테스트 — API 호출 없음 / 임시 장부만 사용·종료 시 삭제')
    print('상품:',len(ctx['products']),'개 / 여행지:',ctx['trip']['destination'],'/ 예산 통화:',ctx['trip']['currency'])
    print('오프라인 가상 맥락입니다. 일본은 기존 JPY 시연 환율, 방콕 THB 예산은 환산 없음.')
    print('테스트 예산:',ctx['trip']['budget'],ctx['trip']['currency'],'/ 사용액:',ctx['spending']['trip_spent'],'/ 도보 많은 일정 2일 (가상 입력)')
    print('실제 구매 필터·수량·금액 계산을 실행합니다. AI 순위는 규칙 기반 모의 응답입니다.')
    if args.once:
        display(run_query(node,config,ctx,args.once,args.verbose));return 0
    print('예: 마사지를 받고 싶어 / 비가 와 우산 추천해줘 / USB-C 폰 배터리가 부족해')
    print('명령: /port USB-C, /port Lightning, /outlet yes|no, /budget 원, /spent 원, /approve 1|2, /reject, /again, /reset, q')
    last=None;pending=None
    while True:
        try:text=input('입력> ').strip()
        except (EOFError,KeyboardInterrupt):print('\n종료');return 0
        if text.lower() in {'q','quit','exit'}:return 0
        if not text:continue
        if text=='/reset':ctx=initial_context(args.destination);last=None;pending=None;print('테스트 입력 초기화');continue
        if text.startswith('/approve') or text=='/reject':
            if pending is None:print('먼저 구매 상담을 입력하세요.');continue
            try:
                proposal=deepcopy(pending['draft_proposal'])
                if text=='/reject':
                    response='rejected'
                else:
                    index=int(text.partition(' ')[2] or '1')-1
                    choices=proposal.get('final_recommendations') or []
                    if index<0 or index>=len(choices):raise ValueError('추천 번호를 확인해 주세요.')
                    selected=choices[index]
                    proposal['recommended']={k:selected.get(k) for k in ('name','price','currency','quantity','unit_count','total_price','total_in_trip_currency')}
                    proposal['category']=selected.get('category') or proposal.get('category')
                    proposal['item']=selected['name']
                    response='approved'
                from purchase_budget_ledger import save_decision,sync_purchase_budget
                previous_spent=ctx['spending']['trip_spent']
                save_decision({'context_data':ctx,'draft_proposal':proposal,'user_decision':{'status':response}},response)
                ctx=sync_purchase_budget(ctx);pending=None
                print('구매 확정 완료' if response=='approved' else '거절 완료: 차감 없음')
                print(f"사용액: {previous_spent:,.0f} → {ctx['spending']['trip_spent']:,.0f} KRW / 남은 예산: {ctx['trip']['budget']-ctx['spending']['trip_spent']:,.0f} KRW")
                print('다음 구매 상담에 이 금액을 사용합니다. 임시 장부이며 실제 결제가 아닙니다.')
            except (ValueError,IndexError) as e:print('확정하지 못했습니다:',str(e))
            continue
        if text.startswith('/') and text!='/again':
            command,_,value=text.partition(' ')
            try:
                if command=='/port' and value in {'USB-C','Lightning'}:ctx['purchase_preferences']['phone_connector']=value
                elif command=='/outlet' and value in {'yes','no'}:ctx['purchase_preferences']['outlet_available']=value=='yes'
                elif command in {'/budget','/spent'} and int(value)>=0:
                    if command=='/budget':ctx['trip']['budget']=int(value)
                    else:
                        ctx['spending']['trip_spent']=int(value)
                        ctx['spending'].pop('_purchase_budget_overlay',None)
                else:raise ValueError()
                print('테스트 조건 변경 완료. 원래 요청을 다시 쓰거나 /again을 입력하세요.')
            except ValueError:print('명령 값을 확인해 주세요.')
            continue
        if text=='/again':
            if last is None:print('먼저 구매 요청을 입력하세요.');continue
            text=last
        last=text
        try:
            pending=run_query(node,config,ctx,text,args.verbose)
            ctx=pending['context_data']
            display(pending)
        except Exception as e:print('테스트 오류:',type(e).__name__,str(e))

def main():
    import db_init
    # Both legacy decision logging and the purchase ledger use only a disposable test DB.
    with tempfile.TemporaryDirectory(prefix='purchase_test_') as folder:
        with patch.object(db_init,'DB_PATH',Path(folder)/'test_only.db'):
            return _main()

if __name__=='__main__':raise SystemExit(main())
