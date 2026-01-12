from flask import Flask, render_template, jsonify, request
from modules.analytics import get_dashboard_data

# HTML 파일을 templates 폴더가 아닌 현재 폴더에서 찾도록 설정
app = Flask(__name__, template_folder='.')

# 한글 인코딩 설정
app.config['JSON_AS_ASCII'] = False

@app.route('/')
def index():
    """대시보드 메인 페이지 렌더링"""
    return render_template('dashboard.html')

@app.route('/api/stats')
def api_stats():
    """
    프론트엔드에서 요청하는 통계 데이터를 반환하는 API
    Query Parameter: period (예: last_7, today 등)
    """
    period = request.args.get('period', 'last_7')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    # analytics 모듈을 통해 데이터 가져오기
    data = get_dashboard_data(period, start_date=start_date, end_date=end_date)
    
    return jsonify(data)

if __name__ == '__main__':
    app.run(debug=True, port=5000)