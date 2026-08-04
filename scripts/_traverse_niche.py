"""遍历全部分类，找出真实总书数最小（最冷门）的类目，并取该类目下最火的书。

- 用 gender=-1（不限）查询各分类的 total_count（封顶 10000，小类目返回真实值）。
- 按 category_id 去重（同一分类的不同性别条目只算一次）。
- 对最冷门类目用 sort=0（最热）取第一页，解析 read_count 找最火的书。
- 中间结果落盘 scripts/.niche_scan.json，便于断点续跑。
"""
import sys, json, time, re

sys.path.insert(0, 'scripts')
from client import FanqieHttp

OUT = 'scripts/.niche_scan.json'
cats = json.load(open('scripts/categories.json', encoding='utf-8'))
http = FanqieHttp()


def parse_read_count(s):
    if not s:
        return -1
    m = re.search(r'([\d.]+)\s*(万|亿)?', s)
    if not m:
        return -1
    num = float(m.group(1))
    unit = m.group(2)
    if unit == '万':
        num *= 1e4
    elif unit == '亿':
        num *= 1e8
    return num


def query(cat_id, gender, sort=0):
    return http.get_json(
        '/api/author/library/book_list/v0/',
        {
            'page_count': 18, 'page_index': 0, 'gender': gender,
            'category_id': cat_id, 'creation_status': -1, 'word_count': -1,
            'book_type': -1, 'sort': sort,
        },
    )


# 去重：同一个 category_id 只查一次
seen = {}
for c in cats['categories']:
    cid = c['category_id']
    if cid in seen:
        continue
    gender = -1 if -1 in c.get('genders', [-1]) else c['genders'][0]
    seen[cid] = {'name': c['name'], 'category_id': cid, 'gender': gender}

results = {}
try:
    saved = json.load(open(OUT, encoding='utf-8'))
    results = saved.get('results', {})
except Exception:
    pass

keys = list(seen.keys())
for i, cid in enumerate(keys):
    if str(cid) in results:
        continue
    meta = seen[cid]
    try:
        d = query(cid, meta['gender'])
        data = d.get('data', {})
        total = data.get('total_count')
        results[str(cid)] = {
            'name': meta['name'], 'category_id': cid,
            'gender': meta['gender'], 'total_count': total,
        }
    except Exception as e:
        results[str(cid)] = {
            'name': meta['name'], 'category_id': cid,
            'gender': meta['gender'], 'total_count': None, 'error': str(e)[:80],
        }
    if (i + 1) % 20 == 0:
        json.dump({'results': results}, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print(f'progress {i+1}/{len(keys)}', flush=True)
    time.sleep(0.28)

json.dump({'results': results}, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

# 找最小真实 total_count（排除 None / 封顶 10000 优先）
vals = [(v['total_count'], k, v) for k, v in results.items() if isinstance(v.get('total_count'), int)]
# 先按真实值（<10000）排序，没有则按全部
real = [x for x in vals if x[0] < 10000]
pool = real if real else vals
pool.sort(key=lambda x: x[0])
min_total, min_k, min_v = pool[0]
print('MIN category:', min_v, flush=True)

# 取最火的书
mc = query(min_v['category_id'], min_v['gender'], sort=0)
books = mc.get('data', {}).get('book_list') or []
best = None
best_rc = -1
for b in books:
    rc = parse_read_count(b.get('read_count', ''))
    if rc > best_rc:
        best_rc = rc
        best = b
print('HOTTEST book:', json.dumps({
    'name': best.get('book_name'), 'author': best.get('author'),
    'read_count': best.get('read_count'), 'category': min_v['name'],
    'total_count': min_total,
}, ensure_ascii=False), flush=True)
