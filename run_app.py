"""Launch this project with the current Python; preserve its existing settings."""
import argparse
import ast
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parent


def project_check():
    required=['streamlit_app.py','graph_core.py','purchase_nodes.py','purchase_destination_data.py',
              'purchase_streamlit.py','purchase_view.py','config.py','requirements.txt']
    for name in required:
        if not (ROOT/name).is_file():raise RuntimeError('프로젝트 파일 누락: '+name)
    for path in ROOT.glob('*.py'):ast.parse(path.read_text(encoding='utf-8-sig'))
    counts={'osaka_care_products.json':5,'rain_products.json':5,'battery_products.json':5,'bangkok_products.json':4}
    total=0
    for filename,count in counts.items():
        rows=json.loads((ROOT/filename).read_text(encoding='utf-8'))
        if len(rows)!=count:raise RuntimeError(filename+' 상품 수 확인 필요')
        for row in rows:
            image=row.get('image_local_path')
            if not image or not (ROOT/image).is_file():raise RuntimeError('상품 이미지 누락: '+str(row.get('id')))
        total+=len(rows)
    return total


def launch_env():
    # No overrides for CONTEXT_SOURCE, ACTION_WRITE, purchase data, or FX mode.
    return os.environ.copy()


def launch_command():
    return [sys.executable,'-m','streamlit','run',str(ROOT/'streamlit_app.py')]


def dependency_check():
    modules=['streamlit','langgraph','langchain_core','langchain_google_genai','dotenv','pydantic','googleapiclient']
    missing=[name for name in modules if importlib.util.find_spec(name) is None]
    if missing:
        raise RuntimeError('현재 Python 환경에 없는 패키지: '+', '.join(missing)+
                           '\n기존 앱을 실행하던 환경을 사용하세요. 필요한 경우 이 환경에서 python -m pip install -r requirements.txt 를 실행하세요.')


def main():
    parser=argparse.ArgumentParser(description='기존 환경과 설정으로 Streamlit 실행')
    parser.add_argument('--check',action='store_true',help='파일·상품·사진 경로만 확인')
    args=parser.parse_args()
    total=project_check()
    print(f'프로젝트 문법·상품 {total}개·사진 경로 확인 완료')
    if args.check:return
    dependency_check()
    print('기존 Python 환경과 설정을 유지해 앱을 실행합니다. 종료: Ctrl+C',flush=True)
    subprocess.run(launch_command(),cwd=ROOT,env=launch_env(),check=True)


if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:print('\n앱을 종료합니다.')
    except (OSError,RuntimeError,subprocess.CalledProcessError) as exc:
        print('실행하지 못했습니다:',exc)
        raise SystemExit(1)
