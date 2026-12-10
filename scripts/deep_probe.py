"""深水区实测：库存扣减 / 金额计算 / 幂等 / 登出失效（人机对比实验用）"""
import json
import urllib.request

BASE = "http://127.0.0.1:8600"


def call(method, path, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        r = urllib.request.urlopen(req, timeout=10)
        return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, {}


s, login = call("POST", "/api/demo/login", {"username": "demo", "password": "demo123"})
token = login["data"]["token"]
print("登录:", s)

_, before = call("GET", "/api/demo/products?size=3")
print("下单前库存:", [(p["id"], p["stock"]) for p in before["items"]])

s, order = call("POST", "/api/demo/orders", {"product_id": 1, "qty": 2}, token)
amt = order["data"]["amount"]
print(f"下单: {s} amount={amt}  金额核对(399*2=798): {'PASS' if amt == 798 else 'FAIL'}")

_, after = call("GET", "/api/demo/products?size=3")
b1 = next(p["stock"] for p in before["items"] if p["id"] == 1)
a1 = next(p["stock"] for p in after["items"] if p["id"] == 1)
print(f"库存扣减: 下单前 {b1} → 下单后 {a1}  判定: {'PASS(已扣减)' if a1 < b1 else 'FAIL(未扣减=缺陷)'}")

_, o1 = call("POST", "/api/demo/orders", {"product_id": 2, "qty": 1}, token)
_, o2 = call("POST", "/api/demo/orders", {"product_id": 2, "qty": 1}, token)
same = o1["data"]["order_id"] == o2["data"]["order_id"]
print(f"幂等: 第一次 {o1['data']['order_id']} / 第二次 {o2['data']['order_id']}  判定: "
      f"{'PASS(同一单)' if same else 'FAIL(生成两单=无幂等保护=缺陷)'}")

s, _ = call("POST", "/api/demo/logout", {}, token)
s2, _ = call("POST", "/api/demo/orders", {"product_id": 1, "qty": 1}, token)
print(f"登出失效: 登出后再下单 → {s2}  判定: {'PASS(已失效)' if s2 == 401 else 'FAIL(token 仍可用)'}")
