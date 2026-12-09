"""评测数据集：20 个接口场景 × 4 个质量要点（沿用 v1 金标题库，作为不回退基线）。

分层依据（Inspect 的 task/dataset+solver+scorer 思路）：
- dataset：本文件，只负责「测什么」
- solver：   solver.py，只负责「怎么跑」
- scorer：   scorer.py，只负责「怎么判分」
"""
from __future__ import annotations

# (类别, 接口描述, 4 个质量要点)
GOLDEN: list[tuple[str, str, list[str]]] = [
    # ① REST CRUD
    ("CRUD", "POST /api/users/register，参数 username(3-20位字母数字,必填), password(6-18位,必填), email(选填) 注册用户",
     ["有效等价类", "无效参数", "边界值", "可执行断言"]),
    ("CRUD", "GET /api/products?page=1&size=20&sort=price 商品列表分页查询，page>=1, size 1-100",
     ["分页边界", "排序参数", "默认值", "可执行断言"]),
    ("CRUD", "PUT /api/orders/{id} 更新订单状态，status 枚举 pending/paid/shipped/cancelled",
     ["枚举有效值", "非法枚举", "不存在id", "可执行断言"]),
    ("CRUD", "DELETE /api/cart/items/{id} 删除购物车项，需登录 token",
     ["正常删除", "未登录", "不存在id", "可执行断言"]),
    # ② 边界敏感
    ("边界", "POST /api/files/upload 文件上传 multipart，大小限 10MB，类型 jpg/png/pdf",
     ["大小边界", "类型校验", "超限拒绝", "可执行断言"]),
    ("边界", "GET /api/search?q=关键词&limit=50 搜索接口，q 长度 1-200，limit 1-100",
     ["长度边界", "空查询", "特殊字符", "可执行断言"]),
    ("边界", "POST /api/batch/delete 批量删除，ids 数组 1-100 个元素",
     ["数量边界", "空数组", "超量拒绝", "可执行断言"]),
    ("边界", "POST /api/sms/send 发短信，phone 11 位手机号，code 6 位数字，限流 5 次/小时",
     ["手机号格式", "限流边界", "验证码格式", "可执行断言"]),
    # ③ 业务流程
    ("流程", "POST /api/pay 支付下单，amount(分,>0), balance 用户余额，余额不足应失败",
     ["正常支付", "余额不足", "金额边界", "可执行断言"]),
    ("流程", "POST /api/stock/deduct 库存扣减 sku_id + quantity(>=1)，库存不足应失败",
     ["正常扣减", "库存不足", "并发语义", "可执行断言"]),
    ("流程", "POST /api/coupons/apply 领券，每人限 1 张，活动期外应拒绝",
     ["正常领取", "重复领取", "过期拒绝", "可执行断言"]),
    ("流程", "POST /api/refund 退款申请，仅已支付订单可退，金额<=原订单",
     ["正常退款", "状态校验", "金额校验", "可执行断言"]),
    # ④ 异常安全
    ("安全", "GET /api/admin/users 管理接口，仅 admin 角色可访问",
     ["越权拒绝", "未登录", "正常访问", "可执行断言"]),
    ("安全", "POST /api/login 登录接口，密码错误 5 次锁 30 分钟",
     ["锁定机制", "计数边界", "解锁", "可执行断言"]),
    ("安全", "POST /api/comments 发评论 content(1-500字)，防 XSS 注入 <script>",
     ["长度边界", "注入过滤", "正常发布", "可执行断言"]),
    ("安全", "GET /api/rate/limited 限流接口 10 次/分钟，超限返回 429",
     ["限流触发", "窗口重置", "正常调用", "可执行断言"]),
    # ⑤ 契约简单
    ("契约", "GET /api/ping?msg=hi 返回 {echo: msg, len: 长度}",
     ["字段契约", "默认值", "边界长度", "可执行断言"]),
    ("契约", "POST /api/echo 回显接口，body {text: string(<=100)}",
     ["字段契约", "超长拒绝", "空值", "可执行断言"]),
    ("契约", "GET /api/time 返回 {now: ISO 时间, tz: Asia/Shanghai}",
     ["格式校验", "时区正确", "字段完整", "可执行断言"]),
    ("契约", "GET /api/health 健康检查返回 {status: ok, uptime: 秒数}",
     ["状态字段", "数值类型", "字段完整", "可执行断言"]),
]


def by_category() -> dict[str, int]:
    out: dict[str, int] = {}
    for cat, _, _ in GOLDEN:
        out[cat] = out.get(cat, 0) + 1
    return out
