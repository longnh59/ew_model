# Kiểm chứng tại c3af007

[Quay lại kế hoạch](README.md) · [Đọc báo cáo](THAM_DINH_c3af007.md) · [Lệnh kiểm thử](PROMPT_ANTIGRAVITY.md#kiểm-thử)

Các bảng dưới trích nhật ký ngày 21/12/2026 từ bộ dữ liệu tổng hợp. Giữ các phép đo và mã tái hiện, không đưa DB, token, tệp cấu hình riêng hay toàn bộ log lên Git. Mã minh họa lịch sử in kết quả để quan sát, chưa phải unittest hồi quy. Không chạy trên môi trường thật. F là phát hiện của báo cáo, không trùng với nhóm F-xx trong đặc tả.

## Kiểm lại trước khi đưa tài liệu lên nhánh mới

Bản chụp theo SHA gốc, Python 3.13.5, bật cảnh báo mặc định, bộ live_lab được gọi từ root như CI. Không thay đổi runtime. Đây là lần chạy bổ sung, nên thời gian khác với trang 3.

| Bộ | Pass | Lỗi / fail / bỏ qua | Giây | ResourceWarning unclosed database |
|---|---|---|---|---|
| dq_ew | 26 | 0 / 0 / 0 | 61.047 | 16 |
| live_lab | 59 | 0 / 0 / 0 | 8.853 | 7 |
| datamind_deploy | 6 | 0 / 0 / 0 | 0.613 | 0 |

Tổng cộng 91 test đạt và 23 cảnh báo. Không suy ra các ca mới đã được chạy từ con số này.

<a id="cusum"></a>

## Kiểm tra bổ sung về CUSUM

[UC-30.O4](../USE_CASE_KIEM_THU_CHUC_NANG.md#L523-L531) mô tả “vượt h”. [Hàm hiện tại](../../dq_ew/detect.py#L35-L45) so sánh lớn hơn hoặc bằng. Đây là điểm cần làm rõ ở biên bằng nhau, tách khỏi 38 phát hiện lịch sử. Chạy trong dq_ew với Python, kết quả đã quan sát ở bên dưới.

```python
from detect import cusum
for n in (4, 5, 6):
    print(n, cusum([1.5] * n, 1, k=.5, h=5, clip=3))
```

```text
4 (4.0, False)
5 (5.0, True)
6 (6.0, True)
```

## Đối chiếu B và H với hướng kiểm thử

| Phép thử | Điều cần kiểm khi chuyển thành unittest |
|---|---|
| B1, B2, B13, B24, B25 | Kiểm đúng lịch sử cùng thứ, trạng thái sau chốt, bảo trì, phiên bản cuối và cỡ mẫu |
| B3, B4, B5, B6, B21, B26, B28 | Khóa gộp và cửa sổ, nguyên nhân khi đóng, chuyển cấp ưu tiên, giao nhận, SLA theo phút, chuỗi vi phạm và số gốc |
| B7, B10, B15, B16, B19, B20, B27, B29 | Đầu vào biên của phương pháp, tách MAD thuần với pooled, ETA có đủ điều kiện mở, PSI và sigma |
| B8, B11, B12 | Timeout sau truy vấn đầu, kết quả theo spec và trường hợp metadata_only |
| B9, B14, B17, B18 | Vòng lineage, tăng số bảng, validation và ma trận ưu tiên. B14 là phép đo thời gian, không đặt ngưỡng cứng |
| B22, B23 | Đếm thẻ tĩnh chỉ để rà soát. Kiểm thêm DOM thật, vai trò chữ và màu khi hiển thị |
| H1, H2, H3 | Chạy HTTP khi tắt lab và khi có dữ liệu lab. Tách benchmark nguồn SQLite, không dùng làm cam kết tải cho cụm |

## Kết quả quan sát đã chọn

### Hai seed, có và không tiêm lỗi

```text
Trong dq_ew, mỗi cặp dùng Engine mới. Trích trường từ summary và các thời điểm phát hiện.
for seed,inj in [(42,'all'),(42,'none'),(17,'all'),(17,'none')]:
    e=engine.Engine()
    simulate.simulate(e,seed=seed,inject=inj)
    e.replay(auto_label=True)
    s=e.summary()

42 all {'fp_fail_rate': 0.0006, 'precision': 0.624, 'recall_episode': 1.0, 'alerts': 197, 'root_incidents': 42, 'child_incidents': 4, 'notifications': {'P1': 24, 'P2': 15, 'P3': 1}}
[('2026-11-11T05:52:00+07:00', 'FAIL', 22), ('2026-11-12T05:52:00+07:00', 'FAIL', 22), ('2026-11-13T05:52:00+07:00', 'FAIL', 22), ('2026-11-14T05:52:00+07:00', 'FAIL', 25), ('2026-11-15T05:52:00+07:00', 'FAIL', 25), ('2026-11-16T05:52:00+07:00', 'FAIL', 25), ('2026-11-17T05:52:00+07:00', 'FAIL', 28)]
42 none {'fp_fail_rate': 0.0004, 'precision': 0.0, 'recall_episode': None, 'alerts': 67, 'root_incidents': 8, 'child_incidents': 0, 'notifications': {'P1': 5, 'P2': 3}}
[]
17 all {'fp_fail_rate': 0.0003, 'precision': 0.792, 'recall_episode': 1.0, 'alerts': 226, 'root_incidents': 41, 'child_incidents': 6, 'notifications': {'P1': 17, 'P2': 21, 'P3': 1}}
[('2026-11-11T05:52:00+07:00', 'FAIL', 22), ('2026-11-12T05:52:00+07:00', 'FAIL', 22), ('2026-11-13T05:52:00+07:00', 'FAIL', 22), ('2026-11-14T05:52:00+07:00', 'FAIL', 25), ('2026-11-15T05:52:00+07:00', 'FAIL', 25), ('2026-11-16T05:52:00+07:00', 'FAIL', 25), ('2026-11-17T05:52:00+07:00', 'FAIL', 28)]
17 none {'fp_fail_rate': 0.0001, 'precision': 0.0, 'recall_episode': None, 'alerts': 54, 'root_incidents': 2, 'child_incidents': 0, 'notifications': {'P2': 2}}
[]
```

### B1–B14

```text
B1 [{'status': 'FAIL', 'value': 300.0, 'lo': 49.25000000000001, 'hi': 150.75, 'score': 13.793103448275863, 'detail': 'm=100 σ=14.5 z=13.79 [cold-start-pooled]', 'bump': True, 'mode': 'ACTIVE', 'incident_id': 1, 'monitor_id': 'LW01.raw.rows_inserted', 'rowid': 6}]
B2 06:00 [(0, 1)] [('SKIP', 'SHADOW', None)]
B2 08:00 [(1, 1)] [('SKIP', 'SHADOW', None)]
B3 [('2026-11-30', 1), ('2026-12-01', 1), ('2026-12-02', 1), ('2026-12-03', 2), ('2026-12-04', 2)]
B4 [('đã xử lý', '', None, None), ('mới', None, None, None)]
B5 [('P1', '["FR04.raw.missing_periods", "VN.raw.dvhc_het_hieu_luc.rule"]')] [('P2', 'chat+ticket')]
B6 {'dispatched': 1, 'failed': 0, 'exhausted': 0, 'outbox_dir': '/tmp/[temp]'} [('local_outbox', 'SENT')]
B7 0.0 inf
B8 [{'table_name': 'raw_giao_dich', 'tier': 1, 'status': 'ERROR', 'reason': 'statement_timeout', 'detail': 'Vượt thời gian chạy tối đa 300.0s: timeout'}] [('rows_inserted', 200.0)]
B9 RecursionError
B10 ZeroDivisionError
B11 ([{'table_name': 't', 'observed_for': 1, 'collected_at': '2026-11-01', 'metric': 'rows_inserted', 'value': 1.0}, {'table_name': 't', 'observed_for': 1, 'collected_at': '2026-11-01', 'metric': 'numeric_profile', 'column_name': 'amount', 'segment_key': 'mean', 'value': 3.0}, {'table_name': 't', 'observed_for': 1, 'collected_at': '2026-11-01', 'metric': 'numeric_profile', 'column_name': 'amount', 'segment_key': 'max', 'value': 3.0}, {'table_name': 't', 'observed_for': 1, 'collected_at': '2026-11-01', 'metric': 'schema_snapshot', 'payload': {'d': 'INT|YES', 'amount': 'REAL|YES'}}, {'table_name': 't', 'observed_for': 1, 'collected_at': '2026-11-01', 'metric': 'row_count', 'value': 1.0}], [])
B12 KeyError('agg')
SQL sqlite MAX("amount") None {} sqlite3
SQL duckdb APPROX_QUANTILE("amount", 0.95) None {} None
SQL postgresql PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY "amount") SET statement_timeout = 300000 {} None
SQL mysql_singlestore APPROX_PERCENTILE(`amount`, 0.95) None {'read_timeout': 300} None
SQL sqlserver MAX(PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY [amount]) OVER ()) None {'timeout': 300} None
SQL oracle PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY "amount") None {'call_timeout': 300000} None
SQL clickhouse quantile(0.95)(`amount`) SET max_execution_time = 300 {} None
tier 0 0
tier 1 1
tier 2 1
tier 3 2
tier 5 2
tier 6 3
B13 [{'status': 'FAIL', 'value': 1.0, 'lo': None, 'hi': 0, 'score': 1.0, 'detail': '1 gt 0?', 'bump': False, 'mode': 'ACTIVE', 'incident_id': 1, 'monitor_id': 'FR04.raw.missing_periods', 'rowid': 1}]
B14 100 0.0032
B14 300 0.0261
B14 1000 0.2121
```

### B15–B23

```text
B15 {'status': 'FAIL', 'value': 0.073, 'lo': 0.009919532917475727, 'hi': 0.030680467082524268, 'score': 17.768949945472624, 'detail': 'm=0.0203 σ=0.002966 z=17.77', 'bump': True, 'mode': 'ACTIVE', 'incident_id': 1, 'monitor_id': 'LW06.raw.so_dinh_danh.null', 'rowid': 13}
B16 ('FAIL', 0.0, 0.0, 0.0, 0.0, inf)
B17 priority {'Cao': ['P1', 'P1', 'P1', 'P1']}
B17 notify_schedule {}
B17 source_limits {}
B18 16/16
B19 01:30 ('WARN', 'ETA 05:20, so hạn +20 phút', None) False
B19 02:30 ('WARN', 'ETA 06:09, so hạn +69 phút', 1) True
B19 03:30 ('WARN', 'ETA 05:57, so hạn +58 phút', 1) True
B20 0.12017456291512457
B21 06:22 0 0
B21 06:23 0 0
B21 06:53 0 0
B22 [('ui_template.html', 81, 81), ('app.js', 42, 32)]
B23 ffffff 16a34a 3.3
B23 ffffff dc2626 4.83
B23 0d111d 4ade80 10.81
B23 0d111d fb7185 7.0
```

### B24–B28

```text
B24 [('2026-11-24T02:30:00+07:00', 25200000.0, 126000000.0, 0.2, 0), ('2026-11-24T05:52:00+07:00', 2394000.0, 126000000.0, 0.019, 1)]
B25 {'status': 'SKIP', 'value': 0.8, 'lo': None, 'hi': None, 'score': None, 'detail': 'mẫu số 10 < tối thiểu', 'bump': False, 'mode': 'SHADOW', 'incident_id': None, 'monitor_id': 'LW06.raw.so_dinh_danh.null', 'rowid': 5}
B26 [None, None, None, None, 1]
B27 0.25066000000000005
B28 [(1, '["FR04.raw.missing_periods", "LW06.raw.so_dien_thoai.null", "LW06.raw.so_dinh_danh.null"]')]
```

### B29 · đúng dãy UC-23

```text
B29 pure ('FAIL', 2.0300000000000002, 0.25204200000000004, 1.147853, 2.9121470000000005, 20.909213543774445)
B29 live {'status': 'FAIL', 'value': 0.073, 'lo': 0.009919532917475727, 'hi': 0.030680467082524268, 'score': 17.768949945472624, 'detail': 'm=0.0203 σ=0.002966 z=17.77', 'bump': True, 'mode': 'ACTIVE', 'incident_id': 1, 'monitor_id': 'LW06.raw.so_dinh_danh.null', 'rowid': 13}
```

### H1 · tắt lab, trên DB mới

```text
18675 chưa cấu hình token. 18677 có token thử cho POST. GET không gửi token.
18675 healthz 200 12
18675 api/summary 200 461
18675 api/audit 200 5305
18675 daily 403 {"error": "Ở chế độ production (DQ_LAB_MODE=0) bắt buộc cấu hình DQ_API_TOKEN cho thao tác POST /api/run"}
18675 k03 403 {"error": "Ở chế độ production (DQ_LAB_MODE=0) bắt buộc cấu hình DQ_API_TOKEN cho thao tác POST /api/run"}
18675 k04 403 {"error": "Ở chế độ production (DQ_LAB_MODE=0) bắt buộc cấu hình DQ_API_TOKEN cho thao tác POST /api/run"}
18677 healthz 200 12
18677 api/summary 200 461
18677 api/audit 200 5305
18677 daily 403 {"error": "Chế độ giả lập 'daily' của Phòng thử (Lab) bị tắt khi DQ_LAB_MODE=0"}
18677 k03 500 {"error": "Lỗi máy chủ nội bộ"}
18677 k04 500 {"error": "Lỗi máy chủ nội bộ"}

Trích lỗi ghi trên máy chủ
sqlite3.OperationalError: no such table: src_hoso_trogiup
sqlite3.OperationalError: no such table: src_hoso_trogiup
```

### H2 · dữ liệu lab 42 ngày

```text
cd live_lab && python scheduler.py --mode backfill --days 42
[BACKFILL] Hoàn tất 42 ngày (2026-11-09 .. 2026-12-20) | 31 loại metric
  Tổng bản ghi thật trong warehouse.db: 1,037,055
  Tổng điểm metric SQL: 8,316 | Sự cố gốc: 21 | Con: 21 | Thông báo: {'P1': 6, 'P2': 15}

Đường dẫn tương đối | HTTP | bytes | mili giây. Dòng đầu là /
 200 48938 23.2
static/app.js 200 145534 2.0
static/app.css 200 33611 1.5
static/fonts/IBMPlexSans-Regular.woff2 200 24408 1.1
api/summary 200 1209 101.6
api/grid?days=21 200 27275 12.8
api/grid/cell?table=src_hoso_trogiup&day=2026-12-19 200 23559 8.0
api/lineage-health 200 4720 16.7
api/incidents 200 24680 27.0
api/tables 200 8562 1.9
api/monitors 200 21602 1.6
api/policy 200 2552 1.1
api/audit 200 5305 1.0
api/connections 200 2448 0.9
api/assets 200 39208 2.5
api/runs 200 463 1.5
api/downstream-label?table=rpt_tonghop_tinh_ngay 200 7499 3.5
```

### H3 · 10 triệu hàng SQLite

```text
Index, lần, giây, số hàng trong kỳ, số hàng bảng. Không bao gồm tạo bảng hay tạo chỉ mục.
(10000000,)
none 0 0.579 1000000.0 10000000.0
none 1 0.53 1000000.0 10000000.0
none 2 0.59 1000000.0 10000000.0
d 0 0.281 1000000.0 10000000.0
d 1 0.26 1000000.0 10000000.0
d 2 0.255 1000000.0 10000000.0
```

## Cách tái hiện trong bản sao tạm

Mỗi lần thử dùng một thư mục tạm mới, bên trong có hai bản sao của mã tại c3af007 tên là `work` và `repo`. Không sao chép DB, credentials hoặc cấu hình cục bộ. Từ thư mục cha, chạy từng khối Python trong tiến trình mới. Tắt gửi thật và chỉ dùng fixture. Các khối dưới đây là bản ghi của phép thử cũ. Khi tạo unittest hãy dùng thư mục tạm, đóng kết nối, đặt đồng hồ cố định và thay print bằng assertion. Không dùng nhánh thử nằm trong môi trường phục vụ thật.

### B1–B14 · mã đối chiếu

```python
import sys,sqlite3,tempfile,os,time
from datetime import timedelta
sys.path[:0]=['work/dq_ew','work/live_lab','work/datamind_deploy']
import test_doc as q,engine,detect,db_adapters as b,collect_s2,scheduler,notifiers
T='raw_giao_dich'
M=q.MON
def show(e,sql):return [tuple(r) for r in e.con.execute(sql)]
e=engine.Engine()
for i in [28,21,14,7,1,0]:
 out=q.push(e,T,"rows_inserted",M-timedelta(days=i),100 if i else 300)
print('B1',out)
e=engine.Engine();q.null_history(e)
e.ingest(dict(table_name=T,column_name='so_dinh_danh',metric='null_rate',value=0.073,denominator=1000000,numerator=73000,observed_for=str(M),collected_at='2026-12-01T05:52:00+07:00'))
for tm in ['06:00','08:00']:
 e.replay(now='2026-12-01T'+tm+':00+07:00')
 print('B2',tm,show(e,"select is_final,evaluated from metric_point order by rowid desc limit 1"),show(e,"select status,mode,incident_id from result where observed_for='2026-11-30' and monitor_id like 'LW06%'"))
e=engine.Engine()
for i in range(5):q.push(e,T,'missing_periods',M+timedelta(days=i),1)
print('B3',show(e,'select observed_for,incident_id from result'))
e.close(1,'đã sửa');print('B4',show(e,'select status,root_cause,acked_at,assignee from incident'))
e=engine.Engine()
q.push(e,T,'rule_fail_rate',M,.5,'ma_dvhc','VN-DVHC',denominator=10000)
q.push(e,T,'missing_periods',M,1,mm=53)
print('B5',show(e,'select priority,monitor_ids from incident'),show(e,'select priority,channel from notification'))
e=engine.Engine()
q.push(e,T,'missing_periods',M,1)
with tempfile.TemporaryDirectory() as d:
 print('B6',scheduler.dispatch_outbox(e,d,[]),show(e,'select transport,status from notification_delivery'))
print('B7',detect.psi({'A':100},{'B':100}),detect.days_left([(1,101),(2,101),(3,101)],100))
class C:
 description=[('n',)]
 def execute(self,sql,args):
  if 'GROUP BY' in sql: raise TimeoutError('timeout')
 def fetchall(self):return [(200,)]
e=engine.Engine()
r=b.run_with_source_limits([dict(table_name=T,tier=1,fn=lambda ts:collect_s2.collect(e,C(),T,dict(partition_column='d',segment_columns={'ma_tinh':'tinh'}),str(M),'2026-12-01T05:52:00+07:00'))],{'default':dict(e.d['source_limits']['default'],max_concurrent=1)})
e.con.commit();print('B8',r['errors'],show(e,'select metric,value from metric_point'))
e=engine.Engine();e.tables['raw_giao_dich']['upstream']='stg_giao_dich'
try:e.tier('raw_giao_dich')
except Exception as x:print('B9',type(x).__name__)
e=engine.Engine()
try:q.push(e,T,'load_progress',M,0,payload={'rate':0,'expected_total':0})
except Exception as x:print('B10',type(x).__name__)
wh=sqlite3.connect(':memory:');wh.execute('create table t(d int, amount real)');wh.execute('insert into t values(1,3)')
print('B11',b.fetch_day_sqlite_points(wh,'t',dict(partition_column='d',numeric_columns=['amount']),1,'2026-11-01'))
try:b.fetch_day_sqlite_points(wh,'t',dict(scan_mode='metadata_only'),1,'2026-11-01')
except Exception as x:print('B12',repr(x))
for i in b.list_dialects():
 a=b.get_adapter(i['db_type'])
 print('SQL',a.db_type,a.percentile_expr('amount'),a.statement_timeout_sql(300),a.driver_timeout_kwargs(300),i['driver_installed'])
wh.close()
e=engine.Engine()
for s in [0,1,2,3,5,6]: print('tier',s,engine.score_downstream_count(s))
e.maintenance=[dict(table_name=T,start_date=str(M),end_date=str(M),reason='test')]
print('B13',q.push(e,T,'missing_periods',M,1))
for n in (100,300,1000):
 e.tables={str(i):dict(upstream='',tier_override='',regulator='0',core='0',**{x:0 for x in engine.CRITERIA}) for i in range(n)}
 t=time.perf_counter()
 for k in e.tables:e.tier(k)
 print('B14',n,round(time.perf_counter()-t,4))
```

### B15–B23 · mã đối chiếu

```python
import sys, sqlite3, os, time, json, re
sys.path[:0]=['work/dq_ew','work/live_lab','work/datamind_deploy']
import test_doc as q,engine,detect,db_adapters as b,config_store as c,web_app,notifiers
from unittest.mock import patch
from datetime import datetime,timedelta
from pathlib import Path
T='raw_giao_dich'
e=engine.Engine()
q.null_history(e)
print('B15',q.push(e,T,"null_rate",q.MON,.073,"so_dinh_danh",denominator=1e6)[0])
print('B16',detect.mad_band([0]*12,1,3.5,2.5))
pol=web_app.STORE.get_policy_meta()
for k in ['priority','notify_schedule','source_limits']:
 try:print('B17',k,c.validate_default_value(k,{'Cao':['P1']*4} if k=='priority' else {},pol))
 except ValueError as err:print(k,str(err))
e=engine.Engine()
for i in [1,2,3,4]:
 for j,sev in enumerate(e.d['severity_order']):
  assert e.d['priority'][sev][i-1]==['P3 P4 P4 P4','P2 P3 P4 P4','P1 P2 P3 P4','P1 P1 P2 P3'][j].split()[i-1]
print('B18 16/16')
for t,v,r in [('01:30',10.08e6,8400),('02:30',37.8e6,6700),('03:30',63e6,7100)]:
 e.ingest(dict(table_name=T,metric='load_progress',observed_for=str(q.MON),collected_at='2026-12-01T'+t+':00+07:00',value=v,payload=dict(rate=r,expected_total=126e6)))
 e.replay(refresh_ml=False)
 print('B19',t,tuple(e.con.execute('select status,detail,incident_id from result order by rowid desc limit 1').fetchone()),notifiers.get_downstream_label_status(e,'mart_bao_cao_ngay')['labeled'])
print('B20',detect.psi(dict(a=45,b=35,c=20),dict(a=60,b=30,c=10)))
e.con.close()
web_app.CFG_DIR=Path('work/dq_ew'); web_app.MET_DB=Path('cache-test.db')
e=engine.Engine(str(web_app.MET_DB),cfg_dir=web_app.CFG_DIR)
q.push(e,T,'missing_periods',q.MON,1);e.con.commit();e.con.close()
for tm in ['06:22','06:23','06:53']:
 with patch.object(engine,'now_vn',return_value=datetime.fromisoformat('2026-12-01T'+tm+':00+07:00')):
  res=web_app._list_incidents()[0]
  print('B21',tm,res['overdue'],res['escalated'])
print('B22',[(x.name,len(re.findall(r'<th(?: |>)',x.read_text())),len(re.findall(r'<th scope=',x.read_text()))) for x in [Path('repo/live_lab/ui_template.html'),Path('repo/live_lab/static/app.js')]])
for a,d in [('ffffff','16a34a'),('ffffff','dc2626'),('0d111d','4ade80'),('0d111d','fb7185')]:
 def y(h):
  return sum(w*(x/12.92 if x<=0.04045 else ((x+.055)/1.055)**2.4) for w,x in zip([.2126,.7152,.0722],[v/255 for v in bytes.fromhex(h)]))
 print('B23',a,d,round((max(y(a),y(d))+.05)/(min(y(a),y(d))+.05),2))
```

### B24–B28 · mã đối chiếu

```python
import sys
sys.path[:0]=['work/dq_ew']
from test_doc import *
import db_adapters
from datetime import date
e=engine.Engine()
for hh,val in [(2,.2),(5,.019)]:
 push(e,'raw_giao_dich','null_rate',date(2026,11,23),val,'so_dinh_danh',hh=hh,mm=30 if hh==2 else 52,numerator=val*126000000,denominator=126000000)
print('B24',[tuple(r) for r in e.con.execute('select collected_at,numerator,denominator,value,is_final from metric_point')])
print('B25',res(push(e,'raw_giao_dich','null_rate',MON,.8,'so_dinh_danh',numerator=8,denominator=10),'LW06.raw.so_dinh_danh.null'))
e.con.close()
e=engine.Engine()
for m in e.monitors:
 if m['monitor_id']=='FR04.raw.missing_periods':m['consecutive_n']='3'
print('B26',[push(e,'raw_giao_dich','missing_periods',MON+timedelta(days=i),v)[0]['incident_id'] for i,v in enumerate([1,0,1,1,1])])
e.con.close()
print('B27',detect.robust_sigma([1,1,1,1,2],1))
e=engine.Engine()
for i,col in enumerate(['so_dinh_danh','so_dien_thoai']):
 for w in range(6,0,-1):
  push(e,'raw_giao_dich','null_rate',MON-timedelta(weeks=w),.020+w*.001,col,denominator=1e6)
 push(e,'raw_giao_dich','null_rate',MON,.7,col,denominator=1e6)
push(e,'raw_giao_dich','missing_periods',MON,1)
print('B28',[tuple(r) for r in e.con.execute('select id,monitor_ids from incident')])
e.con.close()
```

### H3 · mã đối chiếu

```python
import sys,sqlite3,time,resource
sys.path.insert(0,'work/dq_ew')
import db_adapters as d
c=sqlite3.connect('bench.sqlite')
c.execute('create table x(d int,amount int)')
c.execute('create temp table v(n int)')
c.executemany('insert into v values(?)',[(i,) for i in range(1000)])
for i in range(10):
 c.execute('insert into x select ?,a.n+b.n from v a cross join v b',(i,))
 c.commit()
spec={'partition_column':'d','numeric_columns':['amount']}
print(c.execute('select count(*) from x').fetchone())
for idx in ['none','d']:
 if idx=='d':c.execute('create index ix on x(d)')
 for i in range(3):
  t=time.perf_counter();p,s=d.fetch_day_sqlite_points(c,'x',spec,1,'2026-11-01',timeout_s=300)
  print(idx,i,round(time.perf_counter()-t,3),p[0]['value'],p[-1]['value'])
c.close()
```

### B29 · dữ liệu khác với test T1

Dùng cùng cách nạp như B15 nhưng thay dãy phần trăm bằng 1,80 / 1,86 / 2,00 / 2,06 / 2,20 / 2,26 theo UC-23. So hàm thuần với cấu hình mặc định. Cả hai trả FAIL. Lưu cả dải, điểm z và chế độ sigma. Không sửa cách tính chỉ để khớp dãy mẫu.

### Quy trình HTTP bổ sung

- H1 dùng DB mới và DQ_LAB_MODE=0, mở hai phiên local không có token và có token thử qua biến môi trường. Gửi POST /api/run theo hành động daily, k03, k04 và GET kiểm tra như trên. Không ghi token. Lỗi HTTP phải được so với kết quả DB và log máy chủ đã rút gọn.
- H2 dùng bản sao và DB riêng, backfill từ scheduler 42 ngày, khởi động web_app trên loopback, đọc 17 đường dẫn trên. Thay tham số ngày theo dữ liệu sinh thực tế. Chỉ đo HTTP, không xác nhận hiển thị bằng trình duyệt.
- H3 không chạy cùng lúc với phép thử cần thời gian ổn định. Ghi phiên bản SQLite, thiết bị và trạng thái cache khi so hiệu năng giữa các hệ thống.
