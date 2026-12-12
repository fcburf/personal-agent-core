"""고정 시연 데이터. 실제 매장·실제 위치·실제 배송 조회 결과가 아니다."""
import json
from pathlib import Path
from osaka_context_products import shortlist_for_context
from osaka_purchase_data import get_fx


def run_demo():
    base={'today':'2026-12-10','checked_at':'2026-12-10T20:30:00+09:00',
          'trip':{'currency':'KRW','budget':800000,'end_date':'2026-12-11'},
          'spending':{'trip_spent':121600},'available_minutes':20,
          'trip_schedule':[{'date':'2026-12-11','events':[{'title':'쇼핑 거리','walking_level':'많음'}]}],
          'biometrics':{'recent':[{'date':'2026-12-10','fatigue_level':5}]},'fx':get_fx('demo')}
    reports={
      'note':'날짜·피로도·이동 여유·환율은 가상 시연 입력입니다. 실매장 관측은 넣지 않았습니다.',
      'fatigued_outdoor':shortlist_for_context(base,'leg_air_care',{'purchase_channel':'store','use_place':'outdoors'}),
      'hotel_then_return':shortlist_for_context(base,'leg_air_care',{'purchase_channel':'online','use_place':'hotel','ac_available':True,'use_after_return':True}),
      'foot_manual_options':shortlist_for_context(base,'foot_manual_care',{'purchase_channel':'store','must_fit_bag':True}),
      'cooling_options':shortlist_for_context(base,'leg_cooling',{'purchase_channel':'store'})}
    out=Path(__file__).resolve().parent/'output';out.mkdir(exist_ok=True)
    (out/'context_comparison.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2),encoding='utf-8')
    for label,report in reports.items():
        if not isinstance(report,dict):continue
        print('\n'+label)
        for r in report['candidates']:
            print(r['product']['id'],r['product']['name'],r['status'])
            for msg in r['blocks']+r['checks']:print(' - '+msg)
    print('\n저장:',out/'context_comparison.json')


if __name__=='__main__':run_demo()
