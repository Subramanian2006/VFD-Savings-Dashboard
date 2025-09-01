from flask import Flask, render_template, request, redirect, url_for
import mysql.connector
from datetime import datetime
import seaborn as sns
import matplotlib.pyplot as plt
import pandas as pd
import io
import base64

app = Flask(__name__)

# MySQL configuration
db_config = {
    'host': 'localhost',
    'user': 'root',
    'password': 'system@manager',
    'database': 'vfd_data'
}

@app.route('/', methods=['GET', 'POST'])
def index():
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)

    # Get list of subsystem IDs and NENames
    cursor.execute("SELECT DISTINCT vfdsubsystemid, NEName FROM hourly_btu_consumption")
    subsystems = [{'id': row['vfdsubsystemid'], 'name': row['NEName']} for row in cursor.fetchall()]

    if request.method == 'POST':
        subsystem_type = request.form['subsystem_type']
        subsystem_id = None if subsystem_type == 'generic' else request.form['subsystem_id']
        start_time = request.form['start_time']
        end_time = request.form['end_time']
        start_date = request.form['start_date']
        end_date = request.form['end_date']
        cost_per_kwh = float(request.form['cost_per_kwh'])

        return redirect(url_for('results', subsystem_type=subsystem_type, subsystem_id=subsystem_id, 
                               start_time=start_time, end_time=end_time, 
                               start_date=start_date, end_date=end_date, 
                               cost_per_kwh=cost_per_kwh))

    cursor.close()
    conn.close()

    return render_template('index.html', subsystems=subsystems)

@app.route('/results')
def results():
    subsystem_type = request.args.get('subsystem_type')
    subsystem_id = request.args.get('subsystem_id')
    start_time = request.args.get('start_time')
    end_time = request.args.get('end_time')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    cost_per_kwh = float(request.args.get('cost_per_kwh'))

    if subsystem_type == 'generic':
        savings = calculate_savings_generic(start_time, end_time, start_date, end_date, cost_per_kwh)
        subsystem_details = None
        full_day_heatmap = None
        non_working_hours_heatmap = None
    else:
        savings = calculate_savings(subsystem_id, start_time, end_time, start_date, end_date, cost_per_kwh)
        # Get subsystem details
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        cursor.execute(f"SELECT DISTINCT NEName, Building, FloorName FROM hourly_btu_consumption WHERE vfdsubsystemid = {subsystem_id}")
        subsystem_details = cursor.fetchone()
        cursor.close()
        conn.close()

        full_day_heatmap = create_heatmap(savings['daily_savings'], start_time, end_time, 'full_day')
        non_working_hours_heatmap = create_heatmap(savings['daily_savings'], start_time, end_time, 'non_working')

    return render_template('results.html', savings=savings, subsystem_type=subsystem_type, subsystem_id=subsystem_id,
                           start_time=start_time, end_time=end_time, 
                           start_date=start_date, end_date=end_date, cost_per_kwh=cost_per_kwh,
                           full_day_heatmap=full_day_heatmap,
                           non_working_hours_heatmap=non_working_hours_heatmap,
                           subsystem_details=subsystem_details)
@app.route('/results_generic')
def results_generic():
    start_time = request.args.get('start_time')
    end_time = request.args.get('end_time')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    cost_per_kwh = float(request.args.get('cost_per_kwh'))
    sort_by = request.args.get('sort_by', 'savings_percentage')
    is_suspicious = request.args.get('is_suspicious')
    
    

    savings = calculate_savings_generic(start_time, end_time, start_date, end_date, cost_per_kwh, sort_by, is_suspicious)

    return render_template('results.html', savings=savings, subsystem_type='generic', 
                           start_time=start_time, end_time=end_time, 
                           start_date=start_date, end_date=end_date, cost_per_kwh=cost_per_kwh,
                           full_day_heatmap=None,
                           non_working_hours_heatmap=None,
                           subsystem_details=None)
def calculate_savings(subsystem_id, start_time, end_time, start_date, end_date, cost_per_btu):
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor()
    
    start_hour = int(start_time.split(':')[0])
    end_hour = int(end_time.split(':')[0])
    
    query = f"""
    SELECT date, hour, SUM(btu_consumption) as consumption
    FROM hourly_btu_consumption 
    WHERE vfdsubsystemid = {subsystem_id}
    AND date BETWEEN '{start_date}' AND '{end_date}'
    GROUP BY date, hour
    ORDER BY date, hour
    """
    cursor.execute(query)
    results = cursor.fetchall()
    
    daily_savings = {}
    total_savings = 0
    total_consumption = 0
    
    for date, hour, consumption in results:
        date_str = date.strftime('%Y-%m-%d')
        if date_str not in daily_savings:
            daily_savings[date_str] = {'date': date_str, 'consumption': 0, 'savings': 0, 'hourly_data': {}}
        
        daily_savings[date_str]['consumption'] += consumption
        daily_savings[date_str]['hourly_data'][hour] = consumption
        
        if hour < start_hour or hour >= end_hour:
            daily_savings[date_str]['savings'] += consumption
            total_savings += consumption
        
        total_consumption += consumption
    
    for date_str, data in daily_savings.items():
        data['cost_savings'] = data['savings'] * cost_per_btu
    
    cursor.close()
    conn.close()
    
    return {
        'daily_savings': list(daily_savings.values()),
        'total_consumption': total_consumption,
        'total_savings': total_savings,
        'total_cost_savings': total_savings * cost_per_btu,
        'savings_percentage': (total_savings / total_consumption) * 100 if total_consumption else 0
    }

def create_heatmap(daily_savings, start_time, end_time, hours_type):
    start_hour = int(start_time.split(':')[0])
    end_hour = int(end_time.split(':')[0])
    
    dates = [day['date'] for day in daily_savings]
    hours = list(range(0, 24))  # Fixed hour order from 0 to 24
    
    data = []
    for hour in hours:
        row = []
        for day in daily_savings:
            consumption = day['hourly_data'].get(hour, 0)
            # In non-working hours graph, set working hours' consumption to 0
            if hours_type == 'non_working' and start_hour <= hour < end_hour:
                consumption = 0
            row.append(consumption)
        data.append(row)
    
    df = pd.DataFrame(data, index=hours, columns=dates)
    
    # Set the title based on the type of heatmap
    if hours_type == 'full_day':
        title = 'Full Day Consumption Heatmap'
    elif hours_type == 'non_working':
        title = 'Non-Working Hours Consumption Heatmap'
    
    plt.figure(figsize=(12, 8))
    sns.heatmap(df, cmap='viridis', cbar_kws={'label': 'Consumption (KWH)'})
    
    plt.title(title)
    plt.xlabel('Date')
    plt.ylabel('Hour of Day')
    plt.gca().invert_yaxis()
    
    img = io.BytesIO()
    plt.savefig(img, format='png', bbox_inches='tight')
    img.seek(0)
    
    return base64.b64encode(img.getvalue()).decode()
def calculate_savings_generic(start_time, end_time, start_date, end_date, cost_per_kwh, sort_by='savings_percentage', is_suspicious=None):
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)

    start_hour = int(start_time.split(':')[0])
    end_hour = int(end_time.split(':')[0])

    query = f"""
    SELECT NEName, vfdsubsystemid, SUM(btu_consumption) as total_consumption, SUM(CASE WHEN hour < {start_hour} OR hour >= {end_hour} THEN btu_consumption ELSE 0 END) as total_savings,
           (SELECT COUNT(*) FROM hourly_btu_consumption WHERE vfdsubsystemid = h.vfdsubsystemid AND btu_consumption < 0) > 0 AS is_suspicious,
           ROUND(SUM(CASE WHEN hour < {start_hour} OR hour >= {end_hour} THEN btu_consumption ELSE 0 END) * 100.0 / SUM(btu_consumption), 2) AS savings_percentage
    FROM hourly_btu_consumption h
    WHERE date BETWEEN '{start_date}' AND '{end_date}'
    """

    if is_suspicious is not None:
        if is_suspicious == 'true':
            query += " HAVING is_suspicious = 1"
        elif is_suspicious == 'false':
            query += " HAVING is_suspicious = 0"
    query += f" GROUP BY NEName, vfdsubsystemid ORDER BY {sort_by} DESC"
    cursor.execute(query)
    results = cursor.fetchall()

    daily_savings = []
    total_consumption = 0
    total_savings = 0

    for row in results:
        ne_name = row['NEName']
        subsystem_id = row['vfdsubsystemid']
        total_consumption += row['total_consumption']
        total_savings += row['total_savings']
        daily_savings.append({
            'NEName': ne_name,
            'subsystem_id': subsystem_id,
            'consumption': row['total_consumption'],
            'savings': row['total_savings'],
            'savings_percentage': row['savings_percentage'],
            'cost_savings': row['total_savings'] * cost_per_kwh,
            'is_suspicious': row['is_suspicious']
        })

    cursor.close()
    conn.close()

    return {
        'daily_savings': daily_savings,
        'total_consumption': total_consumption,
        'total_savings': total_savings,
        'total_cost_savings': total_savings * cost_per_kwh,
        'savings_percentage': (total_savings / total_consumption) * 100 if total_consumption else 0
    }
@app.route('/results/<int:subsystem_id>')
def results_specific(subsystem_id):
    start_time = request.args.get('start_time')
    end_time = request.args.get('end_time')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    cost_per_kwh = float(request.args.get('cost_per_kwh'))

    savings = calculate_savings(subsystem_id, start_time, end_time, start_date, end_date, cost_per_kwh)

    # Get subsystem details
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    cursor.execute(f"SELECT DISTINCT NEName, Building, FloorName FROM hourly_btu_consumption WHERE vfdsubsystemid = {subsystem_id}")
    subsystem_details = cursor.fetchone()
    cursor.close()
    conn.close()

    full_day_heatmap = create_heatmap(savings['daily_savings'], start_time, end_time, 'full_day')
    non_working_hours_heatmap = create_heatmap(savings['daily_savings'], start_time, end_time, 'non_working')

    return render_template('results.html', savings=savings, subsystem_type='specific', subsystem_id=subsystem_id,
                           start_time=start_time, end_time=end_time, 
                           start_date=start_date, end_date=end_date, cost_per_kwh=cost_per_kwh,
                           full_day_heatmap=full_day_heatmap,
                           non_working_hours_heatmap=non_working_hours_heatmap,
                           subsystem_details=subsystem_details)

if __name__ == '__main__':
    app.run(debug=True) 
    