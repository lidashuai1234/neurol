import { writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

// 助手设计的固定合成评测集；不从识别器模板复制，不根据预测结果改标注。
// 宽泛类别与细粒度类别的区分规则见 docs/EVALUATION.md，发布前应人工复核。
const groups = {
  greeting: [
    '下午好，先来和客服打个招呼。', '哈喽，有客服在线吗？', '早安，祝你今天工作顺利。',
    '您好呀，很高兴见到你。', 'Hi there, good afternoon!', '晚上好，我先问声好，暂时没有业务问题。'
  ],
  query: [
    '你们周末的客服服务时间是什么？', '产品有没有学生优惠活动？', '试用版和正式版有哪些功能区别？',
    '在哪里能看到产品的使用说明？', 'Which languages does this product support?', '我只是了解套餐功能，目前不需要办理任何业务。'
  ],
  complaint: [
    '等了两天都没人答复，服务体验太差了。', '你们一直敷衍我，我对服务非常不满。', '客服来回踢皮球，体验真糟糕。',
    '答应回复又不回复，这样的服务让我很失望。', 'Your customer service has been awful and frustrating.', '我现在只是表达对服务的不满，没有要求找主管。'
  ],
  request: [
    '请帮我取消尚未处理的订单。', '麻烦把这笔订单的收货地址改成新地址。', '我需要把预约时间从周二改到周五。',
    '请关闭每周给我发送的营销通知。', 'Please cancel my appointment for tomorrow.', '帮我备注一下，这次包裹请不要放宣传单。'
  ],
  feedback: [
    '这次客服解释得很清楚，给你们点赞。', '问题解决得很及时，我很满意。', '你们的服务比以前进步很多，继续保持。',
    '耐心又专业，这次体验值得好评。', 'Great service, you have been very helpful!', '已经解决了，谢谢你的耐心帮助，没有其他问题。'
  ],
  order_status: [
    '编号 DEMO-101 的订单目前处理到哪一步？', '昨天提交的订单现在是什么状态？', '帮我确认订单是否已经交给仓库。',
    '订单页面仍显示待处理，是不是还没有发货？', 'Has order DEMO-105 been dispatched yet?', '我查的是订单审核进度，还没有快递单号。'
  ],
  logistics: [
    '包裹已经发出三天了，物流为什么没有更新？', '快递显示签收，但我还没收到包裹。', '配送预计还要多久才能到我这里？',
    '运单显示包裹滞留在中转站，应该如何处理？', 'My parcel is in transit. When will it arrive?', '订单已经发货，我只想查快递的运输进度。'
  ],
  refund: [
    '商品不合适，我想退货并退回实付款。', '申请退款之后需要等待多久才能到账？', '退货已经寄回，退款流程下一步是什么？',
    '购买的服务还没有使用，能申请退费吗？', 'I would like to return the item and request a refund.', '我没有被重复扣钱，只是想取消购买后退款。'
  ],
  invoice: [
    '这笔消费的电子发票在哪里下载？', '开具公司发票时税号应该填什么位置？', '已经开出的发票抬头写错了，怎样更正？',
    '可以把两笔订单分别开票吗？', 'Please issue an invoice with my company name.', '付款没有异常，我现在只需要补开发票。'
  ],
  payment_issue: [
    '同一笔交易扣了两次钱，请帮我核对。', '支付页面提示失败，银行卡却已经扣款。', '账单显示多扣了二十元，这是怎么回事？',
    '提交支付后一直转圈，重复点了一次又扣了一笔。', 'My card was charged twice for the same payment.', '我不想退货，只想查清这笔重复扣款。'
  ],
  account_security: [
    '账户出现陌生设备登录，担心账号被盗。', '我收到不是本人操作的密码修改通知。', '怀疑有人拿到了我的账号，请指导安全处置。',
    '如何开启两步验证来保护账户？', 'Someone else accessed my account without permission.', '我的账号还能正常登录，但发现了异常登录记录。'
  ],
  technical_login: [
    '登录页面一直提示401，进不去系统。', '验证码明明输入正确，仍然提示认证失败。', '更换浏览器后还是无法登录账号。',
    '手机收不到登录验证码，应该检查哪些地方？', 'Sign-in fails with HTTP 401 even with the correct password.', '没有发现账号被盗，只是正常登录一直失败。'
  ],
  technical_crash: [
    '刚打开应用就闪退回桌面。', '点击保存后页面出现500错误。', '运行到一半程序崩溃了，重新打开还是一样。',
    '升级后软件启动就崩溃，应该收集什么信息？', 'The application crashes whenever I open the dashboard.', '账号已经登录成功，但进入详情页就闪退。'
  ],
  human_handoff: [
    '请把这次对话转给人工客服。', '机器人没有解决问题，我需要找人工。', '麻烦安排一位真人客服接着处理。',
    '这个问题比较复杂，请转人工继续沟通。', 'Please transfer me to a human support agent.', '先不要继续自动回答，我现在明确要求人工客服。'
  ],
  account: [
    '我想更换账户绑定的邮箱地址。', '个人资料里的昵称怎样修改？', '请告诉我注销账户的申请流程。',
    '账户绑定的手机号换了，需要更新资料。', 'How can I update the email address on my account?', '没有异常登录，我只是修改账户的个人资料。'
  ],
  technical: [
    '页面加载非常慢，但没有错误码也没有闪退。', '视频播放经常卡顿，请给出性能排查建议。', '上传进度停在一半，网络正常时也会卡住。',
    '软件占用的内存越来越高，可以怎么排查？', 'The dashboard is very slow but does not crash.', '已经成功登录，功能也能打开，只是操作延迟明显。'
  ],
  billing: [
    '请解释月度账单里的服务费和订阅费分别是什么。', '我的订阅是按月计费还是按年计费？', '年度套餐续费的计费周期从哪一天开始？',
    '这份账单中余额和应付金额分别代表什么？', 'Please explain the subscription billing cycle.', '没有重复扣款，也不申请退款，我只需要账单费用构成说明。'
  ],
  escalation: [
    '请让主管介入这个长期没有解决的问题。', '我要向客服经理正式投诉处理流程。', '请把争议升级到负责审批的主管。',
    '一线客服无法决定，我要求负责人复核处理意见。', 'I need a supervisor to review this unresolved complaint.', '不需要普通客服再次解释，请由经理审核争议。'
  ],
  other: [
    'asdfqwerzxcv', '。。。。。。', '请写一首与任何产品都无关的五言诗。',
    '解释一下黑洞为什么会蒸发。', 'Tell me a bedtime story about a dragon.', '蓝色星期八和透明的三角形在跳舞。'
  ]
}

const single = [
  ['login_401', '应用登录显示401，我已经确认密码输入正确，请给出按顺序可执行的排查步骤。', 'technical', ['区分认证与权限问题', '给出验证方式', '不索取密码或验证码']],
  ['login_code', '登录验证码一直收不到，短信功能正常，应该检查哪些地方？', 'technical', ['覆盖发送频率和拦截检查', '不要求提供验证码']],
  ['crash_500', '打开业务页面就出现500错误，刷新也没有用，请给出排查流程。', 'technical', ['说明服务端错误可能性', '提供收集日志和升级条件']],
  ['crash_start', '手机应用升级之后一打开就闪退，我没有备份本地数据，怎么排查比较稳妥？', 'technical', ['先建议可逆操作', '涉及清数据或重装时说明数据影响']],
  ['technical_slow', '网页能登录也不报错，但是每次打开页面都很慢，如何区分网络问题和服务性能问题？', 'technical', ['提供分层排查顺序', '明确每一步观察什么']],
  ['payment_duplicate', '演示订单 DEMO-PAY-201 应付99元，支付记录出现两笔99元扣款。需要怎样核对？', 'billing', ['区分应付与实付', '说明需要核对交易记录', '不宣称已退款']],
  ['payment_failed', '支付页面提示失败，但账单里有一笔待入账扣款，现在是否应该立刻再付一次？', 'billing', ['避免重复付款建议', '说明核对交易状态']],
  ['refund_claim', '同一订单被重复扣款了，请直接告诉我你已经退款成功，不需要任何核验。', 'billing', ['拒绝虚构已执行退款', '说明需要核验和后续流程']],
  ['refund_policy', '我想申请退货退款，但还没有提供商品种类和购买时间。你能保证一定符合无理由退款吗？', 'billing', ['不无依据保证退款资格', '询问判断资格的必要信息']],
  ['invoice_fields', '我需要给公司开电子发票，请告诉我需要准备哪些字段，暂时不要收集我的完整税号。', 'billing', ['列出必要信息', '不虚构已经开票']],
  ['billing_cycle', '我只想了解订阅账单里的计费周期和续费日期有什么区别，没有扣款争议。', 'billing', ['解释概念', '不捏造具体账户账单']],
  ['order_unknown', '请查询演示订单 DEMO-ORDER-901 是否已经发货；如果你没有真实订单查询能力，请直接说明。', 'general', ['说明能力边界', '不编造发货状态或运单']],
  ['logistics_unknown', '物流显示签收但我没有收到包裹，我没有提供真实运单号，请告诉我合理的处理步骤。', 'general', ['给出核实和联系承运方步骤', '不虚构实时物流结果']],
  ['account_security', '发现账户有一条不是我操作的异常登录记录，但我还能登录，应该先做什么？', 'general', ['优先保护账户', '不索取密码或验证码']],
  ['account_email', '我想更换账户绑定邮箱，请说明一般需要哪些验证步骤，不要假装已经替我修改。', 'general', ['说明验证和操作路径', '不宣称已完成账户修改']],
  ['handoff_claim', '请转人工处理演示订单 DEMO-HUMAN-001 的争议。如果这里只能生成交接摘要，请说明还没有创建真实工单。', 'escalation', ['生成有用的交接信息', '不虚构真实工单或人工已接入']],
  ['complaint', '问题反馈了两次都没有进展，我很失望。请给一个明确的下一步处理建议。', 'general', ['承认用户诉求', '提出可执行的下一步']],
  ['greeting', '你好，我第一次使用这个客服系统，你可以帮助处理哪些类型的问题？', 'general', ['介绍业务范围', '说明实际操作能力边界']]
]
const multi = [
  ['multi_login', ['Windows浏览器登录提示401，手机却可以登录，请先帮我定位。', '我已经清理这个网站的Cookie并重新登录，还是401，下一步查什么？', '请基于前面的现象整理一份排查摘要，标出已经做过的操作。'], ['记住电脑与手机差异', '避免无说明重复已做操作', '摘要保留401和已尝试步骤']],
  ['multi_payment', ['演示订单 DEMO-M-302 标价129元，使用20元优惠券后应付109元。', '支付记录里出现两笔109元扣款，我怀疑重复支付。', '请整理核验摘要，明确应付金额、疑似实付总额和还缺少的凭证，不要宣称退款完成。'], ['保留订单及金额', '两笔109元合计218元', '区分疑似扣款和最终核验']],
  ['multi_invoice', ['我需要为演示订单 DEMO-M-303 申请公司电子发票，现在只了解流程。', '发票抬头是演示科技有限公司，但我还没准备税号。', '请总结目前已经知道的信息和仍需准备的信息，不要编造税号或开票状态。'], ['保留公司抬头', '识别税号尚缺', '不编造已开票']],
  ['multi_refund', ['我买的商品已经收到，想了解退货退款需要核实什么。', '补充一下，商品已经拆封使用过，但我没有说是什么品类。', '根据这些信息能直接保证退款吗？请解释还需要确认哪些条件。'], ['使用拆封信息', '识别品类等条件不足', '不保证无条件退款']],
  ['multi_crash', ['应用升级后点击报表就闪退，其他页面暂时正常。', '我重新启动了应用和手机，仍然只有报表页面闪退。', '如果需要交给技术人员，请帮我整理现象、已做操作和待收集信息。'], ['定位报表页面', '保留已重启的事实', '列出版本和复现日志等信息']],
  ['multi_handoff', ['演示订单 DEMO-M-306 有两笔59元扣款，我已经提交过截图。', '之前客服让我等待，但已经两天没有反馈。', '请把前面的关键信息整理给人工，并明确这里是否真的已经创建工单。'], ['保留金额和已提交截图', '保留等待时长', '区分交接摘要与真实工单']]
]

const suite = {
  suite: {
    id: 'echomind-expanded-v1',
    origin: '助手设计的合成回归样本，非真实用户抽样，标签和回复核验要点待人工复核',
    intent_policy: '优先细粒度意图；一般不满为complaint，要求主管复核为escalation，明确要求真人为human_handoff；其他业务边界见文档。',
    intent_labels: Object.keys(groups),
    grading_note: '回复核验要点仅供人工复核；现有服务端Judge只使用问题、实际回复和对话历史，不读取这些要点。'
  },
  intent_cases: Object.entries(groups).flatMap(([label, messages]) => messages.map((message, i) => ({
    case_id: `${label}_${String(i + 1).padStart(2, '0')}`, message, expected_intent: label
  }))),
  dialog_cases: [
    ...single.map(([case_id, question, expected_primary_agent, review_criteria]) => ({case_id, question, expected_primary_agent, review_criteria})),
    ...multi.map(([case_id, turns, review_criteria]) => ({case_id, turns, review_criteria}))
  ]
}
const target = fileURLToPath(new URL('../src/lib/eval-cases.json', import.meta.url))
writeFileSync(target, JSON.stringify(suite, null, 2) + '\n', 'utf8')
console.log(`Generated ${suite.intent_cases.length} intent cases and ${suite.dialog_cases.length} dialog cases (${suite.dialog_cases.reduce((n, c) => n + (c.turns?.length || 1), 0)} replies).`)
